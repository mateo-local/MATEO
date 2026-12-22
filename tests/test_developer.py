import tempfile
from pathlib import Path
from core.project_tools import ProjectIndex,parse_changes,preview_changes,apply_changes
from core.router import choose

def test_router_selects_coder():
 assert choose('corrige este código',['mateo-general','mateo-coder'],'mateo-general')=='mateo-coder'

def test_safe_change_flow():
 with tempfile.TemporaryDirectory() as d:
  root=Path(d);target=root/'main.py';target.write_text('print(1)\n',encoding='utf-8')
  assert ProjectIndex(root).scan()==1
  changes=parse_changes('```json\n{"changes":[{"path":"main.py","content":"print(2)\\n"}]}\n```')
  assert '-print(1)' in preview_changes(root,changes)
  snapshot,written=apply_changes(root,changes)
  assert written==['main.py'] and target.read_text(encoding='utf-8')=='print(2)\n'
  assert (snapshot/'main.py').read_text(encoding='utf-8')=='print(1)\n'

def test_path_escape_blocked():
 with tempfile.TemporaryDirectory() as d:
  root=Path(d)
  changes=[{'path':'../outside.py','content':'bad'}]
  try:apply_changes(root,changes)
  except (ValueError,RuntimeError):pass
  else:raise AssertionError('Path traversal was accepted')
