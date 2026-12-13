"""Exercise the real asset primitives in each project's actual staging filesystem."""
from copy import deepcopy
from pathlib import Path
from threading import RLock
import os
import shutil
import tempfile
from opendirector_contracts import ContractError


class PublicationCheck:
    def __init__(self,publication):
        self.publication=publication
        self.mutex=RLock()
        self.verified={}

    def run(self,project_id):
        with self.mutex:
            layout=self.publication.layout(project_id)
            parent=layout['staging'];files=self.publication.files
            info=parent.stat();key=(project_id,info.st_dev,info.st_ino)
            items=[];directory=None
            try:
                directory=Path(tempfile.mkdtemp(prefix='.publication-check-',dir=parent))
                source=directory/'source';destination=directory/'published';other=directory/'other';metadata=directory/'metadata'
                with files.create(source) as handle:
                    handle.write(b'OpenDirector immutable publication check');files.sync(handle)
                items.append({'name':'write-and-fsync','passed':True})
                files.publish(source,destination)
                a,b=source.stat(),destination.stat()
                if (a.st_dev,a.st_ino)!=(b.st_dev,b.st_ino) or b.st_nlink<2:
                    raise ContractError('PUBLICATION_CHECK_FAILED','Published content is not a hard link')
                items.append({'name':'hard-link-publication','passed':True})
                with files.create(other) as handle:handle.write(b'must not replace');files.sync(handle)
                try:files.publish(other,destination)
                except FileExistsError:pass
                else:raise ContractError('PUBLICATION_CHECK_FAILED','Existing content was replaced')
                with files.read(destination) as handle:
                    if handle.read()!=b'OpenDirector immutable publication check':
                        raise ContractError('PUBLICATION_CHECK_FAILED','Published bytes changed')
                items.append({'name':'no-clobber-and-read','passed':True})
                files.write_once(metadata,b'original')
                try:files.write_once(metadata,b'replacement')
                except FileExistsError:pass
                else:raise ContractError('PUBLICATION_CHECK_FAILED','Existing manifest was replaced')
                with files.read(metadata) as handle:
                    if handle.read()!=b'original':raise ContractError('PUBLICATION_CHECK_FAILED','Manifest bytes changed')
                items.append({'name':'write-once-manifest','passed':True})
            except (OSError,ContractError,NotImplementedError) as error:
                self.verified.pop(key,None)
                items.append({'name':'publication-primitives','passed':False,
                              'code':getattr(error,'code','PUBLICATION_UNSUPPORTED' if isinstance(error,NotImplementedError) else 'PUBLICATION_IO_ERROR'),'errno':getattr(error,'errno',None)})
            finally:
                if directory is not None:
                    try:
                        shutil.rmtree(directory)
                        self.publication.projects.store.files.sync_directory(parent)
                        items.append({'name':'cleanup-and-directory-fsync','passed':True})
                    except OSError as error:
                        items.append({'name':'cleanup-and-directory-fsync','passed':False,'code':'PUBLICATION_IO_ERROR','errno':error.errno})
            report={'stage':'2C','projectId':project_id,'passed':all(x['passed'] for x in items),
                    'directory':str(parent),'items':items}
            if report['passed']:self.verified[key]=deepcopy(report)
            else:self.verified.pop(key,None)
            return report

    def ensure(self,project_id):
        with self.mutex:
            parent=self.publication.layout(project_id)['staging'];info=parent.stat()
            if (project_id,info.st_dev,info.st_ino) in self.verified:return
            report=self.run(project_id)
            if not report['passed']:
                raise ContractError('CAPABILITY_UNAVAILABLE','Publication primitives failed; run the project publication check and retain its report')
