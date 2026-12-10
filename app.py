import os, sqlite3, uuid, hmac, json
from pathlib import Path
from flask import Flask, request, jsonify, send_from_directory, Response, abort
from xml.etree.ElementTree import Element, SubElement, tostring
import requests
app=Flask(__name__,static_folder=None)
app.config['MAX_CONTENT_LENGTH']=25*1024*1024
ROOT=Path(__file__).resolve().parent
DATA=Path(os.getenv('DATA_DIR','/tmp/psyche-media'))
DATA.mkdir(parents=True,exist_ok=True)
def db():
    c=sqlite3.connect(DATA/'media.db')
    c.row_factory=sqlite3.Row
    c.execute('CREATE TABLE IF NOT EXISTS episodes(id TEXT PRIMARY KEY,title TEXT,description TEXT,file TEXT,plays INTEGER DEFAULT 0)')
    return c
def admin():
    secret=os.getenv('ADMIN_TOKEN','')
    if not secret or not hmac.compare_digest(request.headers.get('Authorization',''),'Bearer '+secret): abort(401)
@app.after_request
def headers(r):
    r.headers['X-Content-Type-Options']='nosniff'
    r.headers['Referrer-Policy']='strict-origin-when-cross-origin'
    if request.headers.get('Origin')=='https://jorgediezfelix-ops.github.io':
        r.headers['Access-Control-Allow-Origin']='https://jorgediezfelix-ops.github.io'
        r.headers['Access-Control-Allow-Headers']='Authorization, Content-Type'
        r.headers['Access-Control-Allow-Methods']='GET, POST, OPTIONS'
    return r
@app.get('/api/health')
def health(): return jsonify(status='ok',storage='ephemeral SQLite',publishing=bool(os.getenv('ADMIN_TOKEN')))
@app.route('/api/episodes',methods=['GET','POST'])
def episodes():
    if request.method=='GET':
        with db() as c: return jsonify([dict(r) for r in c.execute('SELECT * FROM episodes')])
    admin()
    f=next(iter(request.files.values()),None)
    title=request.form.get('title','').strip()
    description=request.form.get('description','').strip()
    if not title or len(title)>200 or len(description)>10000 or not f: abort(400)
    ext=Path(f.filename or '').suffix.lower()
    if ext not in ('.mp3','.wav','.m4a','.ogg'): abort(400)
    ident=uuid.uuid4().hex
    filename=ident+ext
    f.save(DATA/filename)
    with db() as c: c.execute('INSERT INTO episodes VALUES(?,?,?,?,0)',(ident,title,description,filename))
    return jsonify(id=ident),201
@app.post('/api/play/<ident>')
def play(ident):
    with db() as c:
        if not c.execute('UPDATE episodes SET plays=plays+1 WHERE id=?',(ident,)).rowcount: abort(404)
    return jsonify(ok=True)
@app.get('/audio/<filename>')
def audio(filename):
    with db() as c:
        if not c.execute('SELECT 1 FROM episodes WHERE file=?',(filename,)).fetchone(): abort(404)
    return send_from_directory(DATA,filename,conditional=True)
@app.get('/api/research')
def research():
    q=request.args.get('q','').strip()
    if not q or len(q)>300: abort(400)
    try:
        r=requests.get('https://www.ebi.ac.uk/europepmc/webservices/rest/search',params={'query':q,'format':'json','pageSize':10},timeout=12)
        r.raise_for_status()
        return jsonify(results=[{k:x.get(k) for k in ('title','authorString','pubYear','doi','id','source','journalTitle')} for x in r.json()['resultList']['result']])
    except (requests.RequestException,ValueError,KeyError): return jsonify(error='Fuente científica temporalmente no disponible'),502
@app.get('/feed.xml')
@app.get('/rss.xml')
@app.get('/podcast.xml')
def feed():
    root=Element('rss',version='2.0'); ch=SubElement(root,'channel')
    for k,v in [('title','PSYCHE — Más allá de la mente'),('description','Psicología y neurociencia'),('link',request.url_root),('language','es')]: SubElement(ch,k).text=v
    with db() as c:
        for e in c.execute('SELECT * FROM episodes'):
            item=SubElement(ch,'item')
            for k,v in [('title',e['title']),('description',e['description']),('guid',e['id'])]: SubElement(item,k).text=v
            p=DATA/e['file']
            if p.exists(): SubElement(item,'enclosure',url=request.url_root+'audio/'+e['file'],length=str(p.stat().st_size),type={'.mp3':'audio/mpeg','.wav':'audio/wav','.m4a':'audio/mp4','.ogg':'audio/ogg'}.get(p.suffix,'application/octet-stream'))
    return Response(tostring(root,encoding='utf-8',xml_declaration=True),mimetype='application/rss+xml')
@app.get('/')
@app.get('/<page>')
def pages(page='index.html'):
    if page not in [x+'.html' for x in ('index','podcast','tv','research','journal','ai','live','community','studio','cms','cloud','agents')]: abort(404)
    return send_from_directory(ROOT,page)
