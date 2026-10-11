import hashlib, re
from uuid import UUID, uuid4
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.db.models import DEFAULT_PROFILE_ID, JobDescription, JobDescriptionVersion, Requirement, RequirementImportance
from app.providers.moonshot import extract_requirements

def create_job(session: Session, data):
    text=data.raw_text.strip(); jid=uuid4(); vid=uuid4()
    job=JobDescription(id=jid,profile_id=DEFAULT_PROFILE_ID,display_name=data.display_name.strip(),company=data.company,location=data.location,source_url=data.source_url,active_version_id=None)
    version=JobDescriptionVersion(id=vid,profile_id=DEFAULT_PROFILE_ID,job_description_id=jid,version_no=1,raw_text=text,content_hash=hashlib.sha256(text.encode()).hexdigest())
    session.add(job);session.flush();session.add(version);session.flush();job.active_version_id=vid;session.flush();return job,version

def list_jobs(session:Session): return list(session.scalars(select(JobDescription).where(JobDescription.profile_id==DEFAULT_PROFILE_ID).order_by(JobDescription.created_at.desc())))
def get_version(session:Session,vid:UUID): return session.scalar(select(JobDescriptionVersion).where(JobDescriptionVersion.id==vid,JobDescriptionVersion.profile_id==DEFAULT_PROFILE_ID))
def list_requirements(session:Session,vid:UUID): return list(session.scalars(select(Requirement).where(Requirement.jd_version_id==vid,Requirement.profile_id==DEFAULT_PROFILE_ID).order_by(Requirement.created_at)))
def source_blocks(text:str):
    blocks=[];cursor=0
    for index, part in enumerate(re.split(r'\n\s*\n',text),1):
        pos=text.find(part,cursor);cursor=pos+len(part)
        if part.strip(): blocks.append({'block_id':f'jd_{index}','text':part.strip(),'start_char':pos,'end_char':cursor})
    return blocks
def update_requirement(session:Session,rid:UUID,data):
    item=session.scalar(select(Requirement).where(Requirement.id==rid,Requirement.profile_id==DEFAULT_PROFILE_ID))
    if item is None:return None
    if item.revision!=data.revision:raise RuntimeError('STALE')
    for field in ('statement','requirement_type','importance','capability_dimension','keywords','user_status'):
        value=getattr(data,field)
        if value is not None:setattr(item,field,value)
    item.revision+=1;session.flush();return item
def extract_version_requirements(session:Session,vid:UUID):
    version=get_version(session,vid)
    if not version:return None
    existing=list_requirements(session,vid)
    if existing:return existing
    blocks=source_blocks(version.raw_text); output=extract_requirements(blocks); lookup={x['block_id']:x for x in blocks}; created=[]
    for item in output.requirements:
        if not set(item.source_block_ids).issubset(lookup):continue
        if item.explicitness.value=='implicit' and item.importance!=RequirementImportance.NORMAL:continue
        locator={'source_block_ids':item.source_block_ids,'blocks':[lookup[x] for x in item.source_block_ids]}
        row=Requirement(id=uuid4(),profile_id=DEFAULT_PROFILE_ID,jd_version_id=vid,statement=item.statement,requirement_type=item.requirement_type,importance=item.importance,capability_dimension=item.capability_dimension,keywords=item.keywords,explicitness=item.explicitness,locator_json=locator)
        session.add(row);created.append(row)
    session.flush();return created
