"""Bounded demo SQL reads preserve the original unbounded API and ownership checks."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
from app import main


class DemoHistory(unittest.TestCase):
    def test_bounded_suffix_and_original_contract(self):
        original=main.DB_PATH
        try:
            with tempfile.TemporaryDirectory() as tmp:
                main.DB_PATH=Path(tmp)/'demo.db'
                with TestClient(main.app) as c:
                    sid=c.post('/api/v1/demo/sessions',json={}).json()['id']
                    with main.connection() as db:
                        for i in range(1000):
                            db.execute('INSERT INTO v1_messages(id,user_id,session_id,role,content,payload,created_at) VALUES(?,?,?,?,?,?,?)',
                                (str(i),'demo',sid,'user' if i%2==0 else 'assistant',str(i),'{}','2026-10-29T00:00:00Z'))
                    path='/api/v1/demo/sessions/'+sid
                    bounded=c.get(path,params={'last_n':20}).json()
                    self.assertEqual(len(bounded['messages']),40)
                    self.assertEqual(bounded['messages'][0]['content'],'960')
                    self.assertTrue(bounded['has_more'])
                    self.assertEqual(len(c.get(path,params={'last_n':40}).json()['messages']),80)
                    self.assertEqual(len(c.get(path,params={'last_n':200}).json()['messages']),400)
                    full=c.get(path).json()
                    self.assertEqual(len(full['messages']),1000)
                    self.assertEqual(set(full),{'session','messages'})
                    self.assertEqual(c.get(path.replace('/demo/','/guest/'),params={'last_n':20}).status_code,404)
                    for value in (0,-1,201,'bad'):
                        self.assertEqual(c.get(path,params={'last_n':value}).status_code,422)
        finally:
            main.DB_PATH=original


if __name__=='__main__':unittest.main()
