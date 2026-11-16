"""Shared transactional project creation, used by normal and demo projects."""
import uuid
from datetime import datetime,timezone

def create(c,name):
 ident=uuid.uuid4().hex[:12]
 c.execute('INSERT INTO cases VALUES(?,?,?)',(ident,name,datetime.now(timezone.utc).isoformat()))
 c.execute('INSERT INTO case_display_numbers(case_id) VALUES(?)',(ident,))
 seq=c.execute('SELECT sequence FROM case_display_numbers WHERE case_id=?',(ident,)).fetchone()['sequence']
 return {'id':ident,'name':name,'display_number':f'WS-{seq:04d}'}
