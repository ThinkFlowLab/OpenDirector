"""The same archive interaction over the native desktop host and browser."""
import os
from pathlib import Path
from uuid import uuid4
from playwright.sync_api import sync_playwright
from opendirector_connection.control import HostControl
from opendirector_cli.client import LocalClient
from .test_node_content import opened
from .test_project_archives import test_project_menu_exports_and_imports_an_editable_independent_copy as roundtrip

ROOT=Path(__file__).resolve().parents[2]


def test_native_project_archive_ui(tmp_path):
 host=HostControl();host.start(web_directory=ROOT/'apps/web/dist',timeout=120)
 try:
  c=LocalClient();pid=c.enter_workspace()['workspace']['projectId']
  c.model_action(dict(contractVersion=1,action='save',operationId=str(uuid4()),expectedRevision=0,config=dict(kind='text',id=None,providerId='deepseek',modelName='controlled-archive',keyAction='replace',apiKey='isolated-archive-never-called'),testToken=None))
  with sync_playwright() as p:
   options={'executable_path':os.environ['CHROMIUM_PATH']} if os.environ.get('CHROMIUM_PATH') else {'channel':'chromium'}
   browser=p.chromium.launch(**options)
   try:
    page=opened(browser);errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
    roundtrip(dict(page=page,client=c,pid=pid,requests=[],errors=errors),tmp_path)
   finally:browser.close()
 finally:host.stop(timeout=30)
