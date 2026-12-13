"""User-facing syntax. Domain command schemas remain authoritative."""
import argparse
import math
from uuid import UUID

from opendirector_contracts import ContractError


class JsonArgumentParser(argparse.ArgumentParser):
    def error(self,message):raise ContractError('CLI_ARGUMENT_ERROR',message)


def identity(value):
    try:
        if str(UUID(value))!=value:raise ValueError()
    except ValueError:raise argparse.ArgumentTypeError('Expected a canonical lowercase UUID')
    return value


def integer(value):
    try:
        number=int(value)
        if not 0<=number<=9007199254740991:raise ValueError()
    except ValueError:raise argparse.ArgumentTypeError('Expected a nonnegative safe integer')
    return number


def positive(value):
    result=integer(value)
    if not result:raise argparse.ArgumentTypeError('Expected a positive integer')
    return result


def timeout(value):
    try:
        result=float(value)
        if not math.isfinite(result) or not 0<result<=3600:raise ValueError()
    except ValueError:raise argparse.ArgumentTypeError('Expected a timeout greater than zero and at most 3600 seconds')
    return result


def connection(parser,*,root=False):
    parser.add_argument('--url',default=None if root else argparse.SUPPRESS,help='Override the discovered loopback host')
    parser.add_argument('--timeout',type=timeout,default=5 if root else argparse.SUPPRESS,help='HTTP timeout in seconds')


def host_options(parser,*,root=False):
    parser.add_argument('--port',type=integer,default=0 if root else argparse.SUPPRESS)
    parser.add_argument('--web-dir',default=None if root else argparse.SUPPRESS)
    parser.add_argument('--dev-origin',action='append',default=[] if root else argparse.SUPPRESS)
    parser.add_argument('--print-url',action='store_true',default=False if root else argparse.SUPPRESS)


def build_parser(version):
    parser=JsonArgumentParser(description='OpenDirector local workbench CLI')
    parser.add_argument('--version',action='version',version=version)
    connection(parser,root=True);host_options(parser,root=True)
    groups=parser.add_subparsers(dest='group',required=True)
    for name in ['health','capabilities','doctor','start','launch','status','stop']:
        command=groups.add_parser(name);connection(command)
        if name in {'start','launch'}:host_options(command)
    def group(name):
        result=groups.add_parser(name);connection(result)
        return result.add_subparsers(dest='action',required=True)
    projects=group('project')
    for name in ['list','create','show','rename','trash','delete-check','changes','watch']:
        command=projects.add_parser(name,aliases=['snapshot'] if name=='show' else ['delete'] if name=='trash' else [])
        connection(command)
        if name not in {'list','create'}:command.add_argument('project_id',type=identity)
        if name in {'create','rename'}:command.add_argument('--name',required=True)
        if name in {'create','rename','trash'}:
            command.add_argument('--operation-id',type=identity)
        if name in {'rename','trash'}:command.add_argument('--expected-revision',type=positive,required=True)
        if name in {'changes','watch'}:command.add_argument('--after',type=integer,default=0)
        if name=='changes':command.add_argument('--limit',type=positive,default=128)
        if name=='watch':command.add_argument('--count',type=positive,help='Stop after this many JSON event frames')
    recycle=group('recycle')
    connection(recycle.add_parser('list'))
    restore=recycle.add_parser('restore');connection(restore)
    restore.add_argument('trash_id',type=identity)
    restore.add_argument('--project',dest='project_id',type=identity,required=True)
    restore.add_argument('--expected-revision',type=positive,required=True)
    restore.add_argument('--operation-id',type=identity)
    commands=group('command')
    for name in ['submit','retry']:
        command=commands.add_parser(name);connection(command)
        command.add_argument('--file',required=True,help='Original JSON envelope path, or - for stdin')
    queries=groups.add_parser('query');connection(queries)
    queries.add_argument('--file',required=True,help='Read-only canvas query JSON, or - for stdin')
    models=group('model')
    connection(models.add_parser('list'))
    action=models.add_parser('action');connection(action)
    action.set_defaults(timeout=120)
    action.add_argument('--file',required=True,help='Model action JSON or - for stdin; credentials are not journaled')
    web=group('web')
    connection(web.add_parser('status'))
    command=web.add_parser('request');connection(command);command.add_argument('--file',required=True,help='Public web request JSON; retain original request identity');command.set_defaults(timeout=40)
    command=web.add_parser('lookup');connection(command);command.add_argument('--project',dest='project_id',type=identity,required=True);command.add_argument('--request-id',type=identity,required=True)
    chat=group('chat')
    state=chat.add_parser('state');connection(state);state.add_argument('--project',dest='project_id',type=identity,required=True)
    send=chat.add_parser('send');connection(send);send.add_argument('--file',required=True,help='ChatRequest JSON; JSON events stream on stdout')
    send.set_defaults(timeout=120)
    skills=group('skill')
    listing=skills.add_parser('list');connection(listing)
    listing.add_argument('--search',default='');listing.add_argument('--source',choices=['all','builtin','user'],default='all')
    listing.add_argument('--after');listing.add_argument('--limit',type=positive,default=20)
    detail=skills.add_parser('show');connection(detail);detail.add_argument('skill_id',type=identity);detail.add_argument('--version',type=positive)
    preview=skills.add_parser('preview');connection(preview);preview.add_argument('--file',required=True);preview.add_argument('--skill',dest='skill_id',type=identity)
    download=skills.add_parser('download');connection(download);download.add_argument('skill_id',type=identity);download.add_argument('--version',type=positive);download.add_argument('--output',required=True)
    action=skills.add_parser('action');connection(action);action.add_argument('--file',required=True)
    for name in ['import','copy','delete']:
        action=skills.add_parser(name);connection(action);action.add_argument('--operation-id',type=identity,required=True)
        if name=='import':
            action.add_argument('--file',required=True);action.add_argument('--skill',dest='skill_id',type=identity)
            action.add_argument('--expected-version',type=positive)
        else:
            action.add_argument('skill_id',type=identity)
            if name=='delete':action.add_argument('--expected-version',type=positive,required=True)
            else:
                action.add_argument('--version',type=positive);action.add_argument('--name',required=True)
    library=group('motion-library')
    listing=library.add_parser('list');connection(listing)
    listing.add_argument('--search',default='');listing.add_argument('--source',choices=['all','builtin','user'],default='all')
    listing.add_argument('--after');listing.add_argument('--limit',type=positive,default=20)
    detail=library.add_parser('show');connection(detail);detail.add_argument('library_id',type=identity);detail.add_argument('--version',type=positive)
    preview=library.add_parser('check-name');connection(preview);preview.add_argument('name')
    save=library.add_parser('save');connection(save);save.add_argument('--file',required=True,help='Exact MotionLibrary SaveRequest JSON; retain operationId on retry')
    delete=library.add_parser('delete');connection(delete);delete.add_argument('library_id',type=identity);delete.add_argument('--expected-version',type=positive,required=True);delete.add_argument('--operation-id',type=identity,required=True)
    add=library.add_parser('add');connection(add);add.add_argument('library_id',type=identity);add.add_argument('--version',type=positive,required=True);add.add_argument('--project',dest='project_id',type=identity,required=True);add.add_argument('--operation-id',type=identity)
    agents=group('agent')
    create=agents.add_parser('new');connection(create)
    create.add_argument('--project',dest='project_id',type=identity,required=True)
    create.add_argument('--title',default='新对话')
    draft=agents.add_parser('draft');connection(draft);draft.add_argument('--file',required=True)
    thread=agents.add_parser('thread');connection(thread);thread.add_argument('--project',dest='project_id',type=identity,required=True);thread.add_argument('session_id',type=identity);thread.add_argument('--before',type=positive);thread.add_argument('--limit',type=positive,default=30)
    submit=agents.add_parser('submit');connection(submit)
    submit.add_argument('--file',required=True,help='Agent SubmitRequest JSON; reuse input.requestId to query uncertain acceptance')
    submit.add_argument('--skill',type=identity,help='Registered skill identity for this Run only')
    submit.add_argument('--skill-version',type=positive)
    submit.set_defaults(timeout=40)
    stop=agents.add_parser('stop');connection(stop)
    stop.add_argument('run_id',type=identity)
    stop.add_argument('--project',dest='project_id',type=identity,required=True)
    for name in ['reconcile','resume']:
        control=agents.add_parser(name);connection(control)
        control.add_argument('run_id',type=identity)
        control.add_argument('--project',dest='project_id',type=identity,required=True)
        if name=='resume':
            control.add_argument('--request-id',type=identity,required=True,help='Stable resume control identity; reuse it on uncertain acceptance')
            control.set_defaults(timeout=40)
    for name in ['sessions','session','messages','runs','run','records','events']:
        command=agents.add_parser(name);connection(command)
        command.add_argument('--project',dest='project_id',type=identity,required=True)
        if name in {'session','messages'}:command.add_argument('session_id',type=identity)
        if name in {'run','records','events'}:command.add_argument('run_id',type=identity)
        if name=='runs':command.add_argument('--session',dest='session_id',type=identity)
        if name=='records':command.add_argument('--kind',required=True,choices=[
            'model_step','tool_call','operation_link','job_link','read_basis','skill_evidence','context_checkpoint','run_control','job_observation','job_wait'])
        if name not in {'session','run'}:
            command.add_argument('--after',type=integer,default=0)
            command.add_argument('--limit',type=positive,default=50)
    upload=groups.add_parser('upload',help='Stage a local file; publish with nodes.import_files or a node content command')
    connection(upload);upload.add_argument('--project',dest='project_id',type=identity,required=True)
    upload.add_argument('--kind',choices=['auto','text','image','video','audio'],default='auto')
    upload.add_argument('--file',required=True,help='Local binary file path; never sent as a server-side path')
    assets=group('asset');download=assets.add_parser('download');connection(download)
    jobs=group('job')
    for name in ['list','get','wait','cancel','reconcile','resume']:
        command=jobs.add_parser(name);connection(command)
        command.add_argument('--project',dest='project_id',type=identity,required=True)
        if name!='list':command.add_argument('job_id',type=identity)
        if name=='list':
            command.add_argument('--status',dest='statuses',action='append',choices=['queued','running','succeeded','failed','cancelled','interrupted'])
            command.add_argument('--node',dest='node_id',type=identity)
            command.add_argument('--bucket',choices=['active','attention','finished'])
            command.add_argument('--limit',type=positive,default=50)
            command.add_argument('--after',help='JSON nextCursor from the preceding page')
        if name=='wait':
            command.add_argument('--after-revision',type=positive,required=True)
            command.add_argument('--wait-ms',type=integer,default=30000)
        if name in {'cancel','reconcile','resume'}:
            command.add_argument('--expected-revision',type=positive,required=True)
            command.add_argument('--operation-id',type=identity)
    download.add_argument('--project',dest='project_id',type=identity,required=True)
    download.add_argument('--asset',dest='asset_id',type=identity,required=True)
    download.add_argument('--output',required=True,help='New client-side output path; existing files are never overwritten')
    bundle=assets.add_parser('bundle');connection(bundle)
    bundle.add_argument('--project',dest='project_id',type=identity,required=True)
    bundle.add_argument('--asset',dest='asset_ids',type=identity,action='append',required=True)
    bundle.add_argument('--output',required=True,help='New client-side ZIP path')
    operations=group('operation')
    connection(operations.add_parser('list'))
    query=operations.add_parser('get');connection(query)
    query.add_argument('operation_id',type=identity)
    scope=query.add_mutually_exclusive_group()
    scope.add_argument('--project',dest='project_id',type=identity)
    scope.add_argument('--creation',action='store_true',help='Query a creation operation without inferring its scope')
    schemas=group('schema')
    schemas.add_parser('list')
    schemas.add_parser('show').add_argument('reference',help='Schema URN, optionally with a JSON pointer fragment')
    return parser
