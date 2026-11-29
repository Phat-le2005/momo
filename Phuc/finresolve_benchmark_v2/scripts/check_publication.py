"""Review the proposed source/docs slice, links and credential exclusions before Git delivery."""
import argparse
import hashlib
import json
import re
import subprocess
from pathlib import Path
from urllib.parse import unquote

BENCH=Path(__file__).resolve().parents[1]
REPO=BENCH.parents[1]
ALLOWED_APP={"FinResolve/README.md","FinResolve/backend/app/ai_core/context.py",
             "FinResolve/backend/app/ai_core/runtime.py","FinResolve/backend/app/ai_core/understanding.py",
             "FinResolve/backend/app/connectors/read_tools.py","FinResolve/backend/app/connectors/tool_contracts.py",
             "FinResolve/backend/tests/test_benchmark_reliability_v2.py"}


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--secret-config",type=Path)
    parser.add_argument("--base",help="Also scan committed changes since this reviewed base")
    args=parser.parse_args()
    raw=subprocess.check_output(["git","ls-files","--modified","--others","--exclude-standard","-z"],cwd=REPO)
    names=set(p for p in raw.decode().split('\0') if p)
    staged=subprocess.check_output(["git","diff","--cached","--name-only","--diff-filter=ACMRT","-z"],cwd=REPO)
    names.update(p for p in staged.decode().split('\0') if p)
    if args.base:
        committed=subprocess.check_output(["git","diff",args.base,"--name-only","--diff-filter=ACMRT","-z"],cwd=REPO)
        names.update(p for p in committed.decode().split('\0') if p)
    names=sorted(names)
    secret_values=[]
    if args.secret_config:
        for line in args.secret_config.read_text(encoding='utf-8-sig').splitlines():
            if '=' in line:
                key,value=line.split('=',1)
                if key.strip() in {'MODEL_API_KEY','GEMINI_API_KEY','GOOGLE_API_KEY'} and value.strip().strip('"\''):
                    secret_values.append(value.strip().strip('"\'').encode())
        assert secret_values,'No literal credential found in requested private scan config'
    errors=[];links=0;size=0
    for name in names:
        path=REPO/name
        if not path.is_file():errors.append('Missing candidate: '+name);continue
        if name not in ALLOWED_APP and not name.startswith('Phuc/finresolve_benchmark_v2/'):
            errors.append('Outside reviewed scope: '+name)
        if any(p in {'datasets','runs','evidence','campaigns','node_modules','__pycache__','.venv','local'} for p in path.relative_to(REPO).parts):
            errors.append('Raw/generated/private path: '+name)
        if path.name.startswith('.env') and path.name!='.env.example':errors.append('Secret config path: '+name)
        if path.suffix.lower() in {'.zip','.docx','.jsonl','.log','.pyc'}:errors.append('Private/raw file type: '+name)
        content=path.read_bytes();size+=len(content)
        if any(value in content for value in secret_values):errors.append('Configured credential detected in '+name)
        if re.search(rb'(?:AIza[A-Za-z0-9_-]{30,}|AQ\.[A-Za-z0-9_-]{35,}|-----BEGIN (?:RSA |EC )?PRIVATE KEY-----)',content):
            errors.append('Credential-shaped content in '+name)
        if len(content)>2_000_000:errors.append('Oversize publication candidate: '+name)
        if path.suffix=='.md':
            for link in re.findall(r'!?\[[^\]]*\]\(([^)]+)\)',content.decode('utf-8')):
                target=link.strip().strip('<>').split('#',1)[0]
                if not target or re.match(r'[A-Za-z]+://|mailto:',target):continue
                links+=1
                if not (path.parent/unquote(target)).exists():errors.append('Broken link in '+name+': '+target)
    assert not errors,'\n'.join(errors)
    print(json.dumps({'pass':True,'candidate_files':len(names),'candidate_bytes':size,
                      'relative_links_checked':links,'literal_credentials_checked':len(secret_values),
                      'credential_matches':0,'raw_or_private_candidates':0}))


if __name__=='__main__':main()
