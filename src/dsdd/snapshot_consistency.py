"""Per-attempt ref capture and bounded read-only Git operations."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
import hashlib
import os
import re
import signal
import subprocess
import time
from . import git
from .errors import Blocked

class CycleTimeout(Exception):
    pass

class UnpinnedRead(Exception):
    pass

class Reader:
    def __init__(self,product,store,deadline):
        self.product=product;self.store=store;self.deadline=deadline;self.cache={};self.table={};self.branches={};self.original=(git.run,git.resolve,git.refs);self.active=False
    def remaining(self):
        left=self.deadline-time.monotonic()
        if left<=0:raise CycleTimeout('snapshot cycle timed out')
        return left
    def run(self,path,*args,data=None,check=True):
        self.remaining();key=(str(Path(path).resolve()),args,hashlib.sha256(data).digest() if data is not None else None,check)
        immutable=False
        if args and args[0] in ('ls-tree','cat-file','merge-base','log','rev-parse','show'):
            revision_args=list(args[1:])
            if '--' in revision_args:revision_args=revision_args[:revision_args.index('--')]
            revision_args=[v for v in revision_args if not v.startswith('-')]
            if args[0]=='cat-file' and revision_args and revision_args[0] in ('blob','commit','tree','tag'):
                revision_args=revision_args[1:]
            expected=2 if args[0]=='merge-base' else 1
            immutable=(len(revision_args)==expected and all(re.fullmatch(r'[0-9a-f]{40,64}(?:\^[0-9]+|~[0-9]+)?(?:\^\{commit\})?',v) for v in revision_args))
            if args==('cat-file','--batch') and data is not None:
                # Batched object reads by full object ID are immutable like the single read.
                immutable=all(re.fullmatch(r'[0-9a-f]{40,64}',line) for line in data.decode(errors='replace').split('\n') if line)
            if self.active and not immutable:
                raise UnpinnedRead(f'Unpinned Git revision: {args}')

        if immutable and key in self.cache:return self.cache[key]
        env={**os.environ,'GIT_TERMINAL_PROMPT':'0','GIT_OPTIONAL_LOCKS':'0','GIT_LITERAL_PATHSPECS':'1'}
        proc=subprocess.Popen(['git','-C',str(path),*args],stdin=subprocess.PIPE if data is not None else subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,env=env,start_new_session=True)
        try:stdout,stderr=proc.communicate(input=data,timeout=self.remaining())
        except (subprocess.TimeoutExpired,CycleTimeout):
            try:os.killpg(proc.pid,signal.SIGTERM)
            except ProcessLookupError:pass
            try:proc.communicate(timeout=1)
            except subprocess.TimeoutExpired:
                try:os.killpg(proc.pid,signal.SIGKILL)
                except ProcessLookupError:pass
                proc.communicate()
            raise CycleTimeout('snapshot cycle timed out')
        result=subprocess.CompletedProcess(proc.args,proc.returncode,stdout,stderr)
        if check and result.returncode:raise Blocked(stderr.decode(errors='replace').strip() or f'Git {args[0]} failed in {path}')
        if immutable:self.cache[key]=result
        return result
    def resolve(self,path,ref,*,required=True):
        key=str(Path(path).resolve()); refs=self.table.get(key)
        if refs is None:raise UnpinnedRead(f'Unknown repository: {path}')
        if re.fullmatch(r'[0-9a-f]{40,64}(?:\^[0-9]+|~[0-9]+)?',ref):sha=ref
        else:
            full=ref if ref.startswith('refs/') else 'refs/heads/'+ref
            if full not in self.branches[key] and not full.startswith(('refs/heads/dsdd/','refs/dsdd/')):raise UnpinnedRead(f'Unpinned ref: {ref}')
            sha=refs.get(full)
        if sha is not None:
            result=self.run(path,'rev-parse','--verify','--end-of-options',sha+'^{commit}',check=False)
            if result.returncode==0:return git.text(result)
        if required:raise Blocked(f'Missing commit {ref} in {path}')
        return None
    def refs(self,path,prefix):
        key=str(Path(path).resolve())
        if key not in self.table or not (prefix in ('refs/heads/dsdd','refs/dsdd') or prefix.startswith(('refs/heads/dsdd/','refs/dsdd/'))):raise UnpinnedRead(f'Unpinned ref prefix: {prefix}')
        return {name:sha for name,sha in self.table[key].items() if name.startswith(prefix)}
    def _repo_refs(self,repo):
        branch=repo.branch if repo.branch.startswith('refs/heads/') else 'refs/heads/'+repo.branch
        result=self.run(repo.path,'for-each-ref','--format=%(refname) %(objectname)','refs/heads/dsdd','refs/dsdd',branch)
        refs=dict(line.split(' ',1) for line in git.text(result).splitlines());return repo.name,str(Path(repo.path).resolve()),branch,refs
    def fingerprint(self):
        self.remaining();out={};table={};branches={};repos=list(self.product.repos.values())
        with ThreadPoolExecutor(max_workers=min(8,max(1,len(repos)))) as executor:
            for name,key,branch,refs in executor.map(self._repo_refs,repos):
                table.setdefault(key,{}).update(refs);branches.setdefault(key,set()).add(branch);out['integration/'+name]=refs.get(branch);out['refs/'+name]=tuple(sorted((k,v) for k,v in refs.items() if k.startswith(('refs/heads/dsdd/','refs/dsdd/'))))
        if self.store:
            root=self.store.path
            def stat(path):
                try:
                    x=path.stat();return (x.st_size,x.st_mtime_ns)
                except FileNotFoundError:return None
            def directory(path):
                try:return tuple(sorted((p.name,stat(p)) for p in path.iterdir() if p.name.endswith('.json')))
                except FileNotFoundError:return ()
            for name in ('products.json','product-branches.json'):out['state/'+name]=stat(root/name)
            out['state/operations']=directory(root/'operations');out['state/drafts']=directory(root/'drafts'/self.product.key)
        return out,table,branches
    @contextmanager
    def pinned(self,table,branches):
        self.table=table;self.branches=branches;self.cache={};self.active=True;git.run=self.run;git.resolve=self.resolve;git.refs=self.refs
        try:yield
        finally:
            git.run,git.resolve,git.refs=self.original;self.active=False
