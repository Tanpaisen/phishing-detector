"""Create private local research connection settings; never load a model or dataset."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import secrets

ROOT=Path(__file__).resolve().parents[2]
DEFAULT_PROFILE=ROOT/'docs/research-serving/research-profile.example.json'


def configure(artifact_run,output,profile_path=DEFAULT_PROFILE):
    artifact_run=Path(artifact_run).resolve(strict=True)
    profile_path=Path(profile_path).resolve(strict=True)
    output=Path(output).absolute()
    # Keep generated tokens outside the Git checkout.
    if output.resolve().is_relative_to(ROOT.resolve()):raise ValueError('CONFIG_MUST_BE_OUTSIDE_REPOSITORY')
    profile=json.loads(profile_path.read_text(encoding='utf-8'))
    manifest_bytes=(artifact_run/'manifest.json').read_bytes()
    if hashlib.sha256(manifest_bytes).hexdigest()!=profile['artifact_manifest_sha256']:raise ValueError('MANIFEST_PIN_MISMATCH')
    manifest=json.loads(manifest_bytes)
    if (manifest['artifact_set_id']!=profile['artifact_set_id'] or manifest['plan_sha256']!=profile['plan_sha256'] or
        manifest['files']['character-lr-v2.joblib']!=profile['model_sha256']):raise ValueError('PROFILE_IDENTITY_MISMATCH')
    config={'RESEARCH_INFERENCE_ENABLED':'1','RESEARCH_SERVICE_TOKEN':secrets.token_urlsafe(48),
        'RESEARCH_CLIENT_TOKEN':secrets.token_urlsafe(48),'RESEARCH_PROFILE_PATH':str(profile_path),
        'RESEARCH_ARTIFACT_RUN':str(artifact_run),'RESEARCH_AI_URL':'http://127.0.0.1:8001'}
    output.parent.mkdir(parents=True,exist_ok=True)
    fd=os.open(output,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,'w',encoding='utf-8',newline='\n') as stream:
        json.dump(config,stream,indent=2);stream.write('\n');stream.flush();os.fsync(stream.fileno())
    return {'status':'LOCAL_RESEARCH_CONFIG_CREATED','secrets_printed':False}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--artifact-run',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    try:print(json.dumps(configure(args.artifact_run,args.output)))
    except FileExistsError:print(json.dumps({'error':'CONFIG_ALREADY_EXISTS_USE_EXISTING_FILE'}));return 1
    except Exception:print(json.dumps({'error':'CONFIG_CREATION_FAILED_CHECK_PROFILE_AND_PATHS'}));return 1
    return 0

if __name__=='__main__':raise SystemExit(main())
