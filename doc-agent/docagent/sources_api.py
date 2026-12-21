"""Sources API: every management/read operation requires an administrator token."""
from . import source_setup
import os
import secrets
import threading
from pathlib import Path
from fastapi import Request,APIRouter,Depends,Header,HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel,ConfigDict,Field,StrictBool
from .sources import Sources,SourcePolicy
from .library_api import store

router=APIRouter()
scan_stop=threading.Event()
scan_thread=None


def scanner():
    from .scanning import Scans
    from . import config
    return Scans(service(),excluded=(config.WORK_DIR,config.OUT_DIR,config.REVIEW_DIR))


def start_scanner():
    global scan_thread
    try:engine=scanner()
    except HTTPException:return
    if scan_thread is None or not scan_thread.is_alive():
        scan_stop.clear();scan_thread=threading.Thread(target=engine.work,args=(scan_stop,),daemon=True);scan_thread.start()


def authorized(x_sources_admin_token: str=Header(default='')):
    from .demo import demo_mode
    if demo_mode():return
    expected=os.environ.get('DOCAGENT_SOURCES_ADMIN_TOKEN','')
    if not expected:raise HTTPException(503,'Sources administration is disabled. Configure DOCAGENT_SOURCES_ADMIN_TOKEN on the server')
    if not secrets.compare_digest(expected.encode(),x_sources_admin_token.encode()):raise HTTPException(403,'Administrator authorization is required')


def workspace_access(request: Request):
    if not getattr(request.state, 'unlocked', False):
        authorized(request.headers.get('X-Sources-Admin-Token', ''))


def service():
    try:return Sources(store,SourcePolicy(source_setup.roots(store)))
    except (ValueError,TypeError):raise HTTPException(503,'Configure DOCAGENT_SOURCE_ROOTS as a JSON array of absolute allowed folders on the server')


class SetupInput(BaseModel):
    paths: list[str] = Field(min_length=1, max_length=50)
    register_sources: StrictBool = Field(default=True, alias='register')


@router.get('/api/source-setup', dependencies=[Depends(workspace_access)])
def setup_status(request: Request):
    local = bool(request.client and request.client.host in ('127.0.0.1', '::1'))
    return {'required': source_setup.needs_setup(store), 'browse': local and os.name == 'nt'}


@router.post('/api/source-setup/browse', dependencies=[Depends(workspace_access)])
def browse_source(request: Request):
    if not request.client or request.client.host not in ('127.0.0.1', '::1'):
        raise HTTPException(403, 'Open Project RICH on this PC to browse folders.')
    # Selection never authorizes a new root. Sources.save validates the path.
    path = call(source_setup.pick_folder)
    if not path:
        return {'path': ''}
    folder = Path(path)
    network = path.startswith('\\\\')
    if os.name == 'nt' and not network:
        import ctypes
        network = ctypes.windll.kernel32.GetDriveTypeW(folder.anchor) == 4  # DRIVE_REMOTE
    return {'path': path, 'name': (folder.name or path)[:120],
            'source_type': 'network' if network else 'local'}


@router.post('/api/source-setup', dependencies=[Depends(workspace_access)])
def setup_sources(body: SetupInput):
    call(lambda: source_setup.configure(store, body.paths, body.register_sources))
    start_scanner()
    return {'configured': True}


class SourceInput(BaseModel):
    model_config=ConfigDict(extra='forbid')
    name: str=Field(min_length=1,max_length=120)
    source_type: str
    path: str=Field(min_length=1,max_length=4096)
    enabled: StrictBool=True
    recursive: StrictBool=True
    description: str=Field(default='',max_length=2000)


class EnabledInput(BaseModel):
    enabled: StrictBool


class ScanInput(BaseModel):
    full: StrictBool=False
    selected: list[str] | None=None


@router.post('/api/sources/scan-all',dependencies=[Depends(workspace_access)])
def scan_all(body: ScanInput):
    engine=scanner();jobs=[];errors=[]
    for source in engine.sources.list():
        if not source['enabled'] or (body.selected is not None and source['id'] not in body.selected):continue
        try:jobs.append(engine.queue(source['id'],body.full))
        except ValueError as exc:errors.append({'source_id':source['id'],'error':str(exc)})
    return {'jobs':jobs,'errors':errors}


@router.post('/api/sources/{identity}/scans',dependencies=[Depends(workspace_access)])
def scan_source(identity: str,body: ScanInput):return call(lambda:scanner().queue(identity,body.full))


@router.get('/api/source-scans',dependencies=[Depends(workspace_access)])
def scan_list():return call(lambda:scanner().list())


@router.get('/api/source-scans/{identity}',dependencies=[Depends(workspace_access)])
def scan_detail(identity: str):return call(lambda:scanner().get(identity))


@router.post('/api/source-scans/{identity}/pause',dependencies=[Depends(workspace_access)])
def scan_pause(identity: str):return call(lambda:scanner().pause(identity))


@router.post('/api/source-scans/{identity}/resume',dependencies=[Depends(workspace_access)])
def scan_resume(identity: str):return call(lambda:scanner().resume(identity))


@router.post('/api/source-scans/{identity}/cancel',dependencies=[Depends(workspace_access)])
def scan_cancel(identity: str):return call(lambda:scanner().cancel(identity))


def call(operation):
    try:return operation()
    except KeyError:raise HTTPException(404,'Source registration not found')
    except ValueError as exc:raise HTTPException(400,str(exc))


@router.get('/sources',response_class=HTMLResponse)
def page():
    from .ui import render_page
    return render_page('sources')


@router.get('/api/sources',dependencies=[Depends(workspace_access)])
def list_sources():return call(lambda:service().list())


@router.post('/api/sources',dependencies=[Depends(workspace_access)])
def create_source(body: SourceInput):return call(lambda:service().save(body.model_dump()))


@router.put('/api/sources/{identity}',dependencies=[Depends(workspace_access)])
def edit_source(identity: str,body: SourceInput):return call(lambda:service().save(body.model_dump(),identity))


@router.patch('/api/sources/{identity}/enabled',dependencies=[Depends(workspace_access)])
def enable_source(identity: str,body: EnabledInput):return call(lambda:service().set_enabled(identity,body.enabled))


@router.delete('/api/sources/{identity}',dependencies=[Depends(workspace_access)])
def delete_source(identity: str):
    call(lambda:service().remove(identity))
    return {'removed':True,'original_files_unchanged':True}
