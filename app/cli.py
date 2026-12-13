"""Local CLI for real research and trusted operator token issuance."""
import argparse, asyncio, json, uuid, os
from pathlib import Path
from sqlalchemy import select
from app.config.settings import get_settings
from app.database.session import init_db,get_db_session
from app.database.models import ResearchJobRow
from app.research_service import run_job
from app.security.authentication import create_access_token

async def research(args):
    from app.api import ResearchRequest
    req=ResearchRequest.model_validate_json(Path(args.input).read_text(encoding='utf-8'))
    if req.report_instruction.get('format','json')!='json':raise ValueError('Only JSON is supported')
    if get_settings().is_production:raise RuntimeError('Use the authenticated HTTP API for production research')
    os.makedirs('data',exist_ok=True);init_db();rid='RES-'+uuid.uuid4().hex
    payload=req.model_dump()
    with get_db_session() as db:db.add(ResearchJobRow(research_id=rid,input=req.topic,constraints_json=payload,status='queued'))
    result=await run_job(rid,payload)
    if result is None:
        with get_db_session() as db:
            j=db.scalar(select(ResearchJobRow).where(ResearchJobRow.research_id==rid));result={'research_id':rid,'status':j.status,'stage':j.current_stage,'report':None}
    path=Path(args.output);path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print('Saved JSON:',path,'status:',result.get('report_status',result.get('status')))
    return 0 if result.get('report_status')=='completed' else 2

def main():
    p=argparse.ArgumentParser();sp=p.add_subparsers(dest='command',required=True)
    r=sp.add_parser('research');r.add_argument('--input',required=True);r.add_argument('--output',required=True)
    t=sp.add_parser('issue-token');t.add_argument('--user',required=True);t.add_argument('--tenant',required=True);t.add_argument('--role',choices=['researcher','admin'],default='researcher');t.add_argument('--minutes',type=int,default=60)
    a=sp.add_parser('init-db')
    args=p.parse_args()
    if args.command=='research':return asyncio.run(research(args))
    if args.command=='init-db':os.makedirs('data',exist_ok=True);init_db();print('Database initialized');return 0
    if get_settings().is_production and (len(get_settings().jwt_secret_key)<32 or get_settings().jwt_secret_key.startswith('dev-only')):raise RuntimeError('Strong JWT secret required')
    if not 1<=args.minutes<=1440:raise ValueError('Token lifetime must be 1–1440 minutes')
    print(create_access_token(args.user,args.tenant,[args.role],args.minutes));return 0
if __name__=='__main__':raise SystemExit(main())
