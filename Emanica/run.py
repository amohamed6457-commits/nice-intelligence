"""Start Emanica locally. Uses Python standard library and the adjacent SQLite database."""
import argparse, contextlib, functools, gzip, json, mimetypes, re, secrets, sys, threading, time, urllib.parse, webbrowser
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import explorer
from store import *
import maintenance as m
WEB=(ROOT/'web').resolve()
TOKEN=secrets.token_urlsafe(24)
cache_lock=threading.RLock()
@functools.lru_cache(maxsize=25)
def packed(name,version):
    with opened() as db:
        db.execute('BEGIN')
        return gzip.compress(compact(explorer.dataset(db,name)).encode(),compresslevel=2,mtime=0)
def cached(name):
    s=DB.stat()
    with cache_lock:
        with opened() as db:
            rev=db.execute('select coalesce(max(change_id),0) from changes').fetchone()[0]
        return packed(name,(s.st_mtime_ns,s.st_size,rev))
def history(db,page):
    count=db.execute('SELECT count(*) FROM changes').fetchone()[0]
    return {'total':count,'size':25,'page':page,'rows':[dict(x) for x in db.execute('SELECT * FROM changes ORDER BY change_id DESC LIMIT 25 OFFSET ?',((page-1)*25,))]}
class Handler(BaseHTTPRequestHandler):
    def log_message(self,format,*args): pass
    @property
    def host(self):return '127.0.0.1:'+str(self.server.server_port)
    def reply(self,body,status=200,mime='application/json; charset=utf-8'):
        if not isinstance(body,bytes):body=compact(body).encode()
        self.send_response(status)
        self.send_header('Content-Type',mime)
        self.send_header('Content-Length',str(len(body)))
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; connect-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        self.end_headers()
        self.wfile.write(body)
    def do_GET(self): self.process(False)
    def do_POST(self): self.process(True)
    def process(self,post):
        try:
            if self.headers.get('Host') not in (self.host,self.host.replace('127.0.0.1','localhost')): return self.reply({'error':'Use the local address printed at startup.'},403)
            if self.headers.get('Sec-Fetch-Site')=='cross-site' and (post or self.path.startswith(('/api/','/data/'))):return self.reply({'error':'Open Emanica locally.'},403)
            url=urllib.parse.urlsplit(self.path)
            path=url.path
            get={k:v[-1] for k,v in urllib.parse.parse_qs(url.query).items()}
            if post:
                if self.headers.get('Origin')!='http://'+self.headers.get('Host') or self.headers.get('Content-Type','').split(';')[0]!='application/json' or not secrets.compare_digest(self.headers.get('X-Emanica',''),TOKEN):
                    return self.reply({'error':'Reload the local page and try again.'},403)
                n=int(self.headers.get('Content-Length','0'))
                if not 0<n<1500000:raise ValueError('Invalid request size')
                data=json.loads(self.rfile.read(n))
                if not isinstance(data,dict):raise ValueError('Invalid request body')
                if path=='/api/save':
                    with opened(write=True) as db: obj=m.save(db,data)
                    with cache_lock:packed.cache_clear()
                elif path=='/api/query':
                    with opened() as db: obj=m.query(db,data['sql'])
                elif path=='/api/backup':
                    with opened() as db: obj={'path':str(backup(db))}
                else:return self.reply({'error':'Not found'},404)
                return self.reply(obj)
            if path.startswith('/api/'):
                with opened() as db:
                    db.execute('BEGIN')
                    if path=='/api/meta':obj={**m.metadata(db),'token':TOKEN}
                    elif path=='/api/browse':obj=m.browse(db,get)
                    elif path=='/api/item':obj=m.item(db,get['table'],int(get['id']))
                    elif path=='/api/changes':obj=history(db,max(1,min(1000000,int(get.get('page',1)))))
                    elif path=='/api/detail':obj=explorer.detail(db,get['id'])
                    elif path=='/api/english':obj=explorer.english(db,get['id'])
                    else:return self.reply({'error':'Not found'},404)
                return self.reply(obj)
            match=re.fullmatch(r'/data/(catalog|economics|history|signals|english|pico|evidence[0-9]{1,2}|ceesp\d{1,5})\.bin',path)
            if match:return self.reply(cached(match[1]),mime='application/octet-stream')
            page={'/':'database.html','/explorer':'index.html'}.get(path,urllib.parse.unquote(path).lstrip('/'))
            filename=(WEB/page).resolve()
            if WEB not in filename.parents or not filename.is_file():return self.reply({'error':'Not found'},404)
            self.reply(filename.read_bytes(),mime={'.js':'text/javascript; charset=utf-8','.css':'text/css; charset=utf-8','.html':'text/html; charset=utf-8','.woff2':'font/woff2'}.get(filename.suffix,mimetypes.guess_type(filename.name)[0] or 'application/octet-stream'))
        except m.Conflict as e:self.reply({'error':str(e)},409)
        except (ValueError,sqlite3.Error,KeyError,TypeError,OverflowError) as e:self.reply({'error':str(e)},400)
        except (BrokenPipeError,ConnectionResetError):pass
        except Exception as e:
            print('Request error:',type(e).__name__,str(e),file=sys.stderr)
            self.reply({'error':'Could not complete the request. See the local terminal for details.'},500)
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--port',type=int,default=int(os.getenv('PORT',8765)))
    p.add_argument('--no-browser',action='store_true')
    args=p.parse_args()
    if not DB.is_file():sys.exit('Extract the complete folder first. Database missing at '+str(DB))
    with opened() as db:
        if db.execute('PRAGMA user_version').fetchone()[0] not in (2,3):
            sys.exit('This version needs the database with the pilot sources (version 2 or 3). Upgrade a copy of yours with the\n'
                     'Emanica-Europe package: py -3 <Emanica-Europe folder>\\Emanica\\tools\\expand.py "'+str(DB)+'" "<new file>"\n'
                     'then point EMANICA_DB at the new file. See README.md, "The pilot sources".')
        db.execute("SELECT count(*) FROM appraisals_fts WHERE appraisals_fts MATCH 'test'").fetchone()
    with ThreadingHTTPServer(('127.0.0.1',args.port),Handler) as server:
        link='http://127.0.0.1:'+str(server.server_port)+'/'
        print('Emanica is running at '+link+'\nDatabase: '+str(DB)+'\nKeep this window open. Press Ctrl+C to stop.',flush=True)
        if not args.no_browser:threading.Timer(.35,lambda:webbrowser.open(link)).start()
        try:server.serve_forever()
        except KeyboardInterrupt:pass
if __name__=='__main__':main()
