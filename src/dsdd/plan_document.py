"""Markdown plan sections and review fingerprints for task plans."""

import re

from .errors import Blocked, Invalid
from .storage import digest


_HEADING = re.compile(r'^## Phase ([a-zA-Z0-9][a-zA-Z0-9._-]*)\s*$')
_HEADING_ANY = re.compile(r'^##\s')
_FENCE = re.compile(r'^\s{0,3}(`{3,}|~{3,})')
_RUNTIME = {'state', 'completed_phases', 'independent_review', 'phase_reviews', 'markdown_sha256',
            'tested', 'configuration_specs_sha', 'manual_parts', 'local_attempts', 'plan_check', 'revision'}


def fingerprints(plan: dict, markdown: str) -> tuple[str, dict[str, str]]:
    if not isinstance(markdown, str) or not markdown.strip():
        raise Invalid('The plan Markdown must not be empty')
    sections, common, current, fence = {}, [], None, None
    for line in markdown.splitlines(keepends=True):
        marker = _FENCE.match(line)
        if marker:
            chars = marker.group(1)
            if fence is None:
                fence = (chars[0], len(chars))
            elif chars[0] == fence[0] and len(chars) >= fence[1]:
                fence = None
        elif fence is None:
            match = _HEADING.fullmatch(line.rstrip('\r\n'))
            if match:
                current = match.group(1)
                if current in sections:
                    raise Invalid(f'Duplicate Markdown phase {current}')
                sections[current] = []
            elif _HEADING_ANY.match(line):
                current = None
        (sections[current] if current is not None else common).append(line)
    if fence:
        raise Invalid('Unclosed fence in plan Markdown')
    phases = plan.get('phases', [])
    phase_map = {phase['id']: phase for phase in phases}
    if len(phase_map) != len(phases) or set(phase_map) != set(sections):
        raise Invalid('Markdown phase headings must match YAML phase IDs exactly')
    if any(not ''.join(body).strip() or len(body) < 2 or not ''.join(body[1:]).strip()
           for body in sections.values()):
        raise Invalid('Each Markdown phase needs a description')
    context = {key: value for key, value in plan.items() if key not in _RUNTIME and key != 'phases'}
    context_hash = digest([context, ''.join(common)])
    # An omitted declaration means impact is unknown, so changes to any phase
    # invalidate it. Explicit dependencies propagate transitively.
    dependencies = {}
    for key, phase in phase_map.items():
        declared = phase.get('review_depends_on')
        if declared is None:
            dependencies[key] = set(phase_map) - {key}
        elif (not isinstance(declared, list) or not all(isinstance(item, str) for item in declared)
              or len(set(declared)) != len(declared) or key in declared
              or set(declared) - phase_map.keys()):
            raise Invalid(f'{key}: invalid review_depends_on phase IDs')
        else:
            dependencies[key] = set(declared)
    inputs = {key: digest([phase_map[key], ''.join(sections[key])]) for key in phase_map}
    result = {}
    for key in phase_map:
        relevant, pending = {key}, [key]
        while pending:
            for dependency in dependencies[pending.pop()] - relevant:
                relevant.add(dependency)
                pending.append(dependency)
        result[key] = digest([context_hash, {name: inputs[name] for name in sorted(relevant)}])
    return digest(markdown.encode()), result


def verify(plan: dict, markdown: bytes | None) -> None:
    if markdown is None or not plan.get('markdown_sha256'):
        raise Blocked('This historical plan has no reviewed Markdown; replan before a new transition')
    try:
        full, phases = fingerprints(plan, markdown.decode('utf-8'))
    except (UnicodeError, Invalid, KeyError, TypeError) as error:
        raise Blocked(f'Invalid reviewed plan Markdown: {error}') from error
    reviews = plan.get('phase_reviews', {})
    if full != plan['markdown_sha256'] or any(
            not isinstance(reviews.get(key), dict) or reviews[key].get('fingerprint') != value
            or not reviews[key].get('review') for key, value in phases.items()):
        raise Blocked('Plan Markdown or its review inputs changed; reverify the plan')
