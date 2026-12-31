#!/bin/bash
# Runtime check of the SEC-003 change: real backend, real sockets, isolated data folder.
P=/private/tmp/claude-501/s/435816368996/scratchpad/preflight
V=/private/tmp/claude-501/s/435816368996/scratchpad/verify
PY=$P/venv/bin/python
export HOME=$V/home ZRA_HOME=$V/zra PYTHONPATH=$P/pypdf72:$P/src/backend/src
export TIKTOKEN_CACHE_DIR=$P/tiktoken-cache NO_PROXY=127.0.0.1 no_proxy=127.0.0.1
rm -rf $V/home $V/zra; mkdir -p $V/home $V/zra
cd $P/src
$PY -c "from zotero_research.launcher import main; main()" > $V/backend.log 2>&1 &
BPID=$!
for i in $(seq 1 60); do [ -f $ZRA_HOME/endpoint.json ] && break; sleep 0.5; done
PORT=$($PY -c "import json;print(json.load(open('$ZRA_HOME/endpoint.json'))['port'])")
for i in $(seq 1 40); do curl -s -o /dev/null http://127.0.0.1:$PORT/v1/proof && break; sleep 0.5; done
echo "backend pid=$BPID port=$PORT"
N=$($PY -c "import secrets;print(secrets.token_hex(32))")
echo "== 1 proof route, no Authorization"
BODY=$(curl -s -w '\n%{http_code}' "http://127.0.0.1:$PORT/v1/proof?nonce=$N")
echo "$BODY" | $PY -c "
import sys,json,hmac,hashlib
raw=sys.stdin.read().strip().rsplit('\n',1); code=raw[1]; d=json.loads(raw[0])
tok=json.load(open('$ZRA_HOME/pairing.json'))['token']
exp=hmac.new(tok.encode(),b'zotero-research-agent/backend-proof/v1\n$PORT\n$N',hashlib.sha256).hexdigest()
print('status',code,'keys',sorted(d),'proof matches expected HMAC:',hmac.compare_digest(str(d.get('proof','')),exp))"
echo "== 2 probes on the proof route"
for q in "nonce=abc" "" "nonce=${N}00" "nonce=$(echo $N | tr a-f A-F)"; do printf '%-18s -> ' "${q:0:14}.."; curl -s -o /dev/null -w '%{http_code}\n' "http://127.0.0.1:$PORT/v1/proof?$q"; done
printf 'Host: evil.example -> '; curl -s -o /dev/null -w '%{http_code}\n' -H 'Host: evil.example' "http://127.0.0.1:$PORT/v1/proof?nonce=$N"
printf 'Origin: evil       -> '; curl -s -o /dev/null -w '%{http_code}\n' -H 'Origin: https://evil.example' "http://127.0.0.1:$PORT/v1/proof?nonce=$N"
printf 'POST               -> '; curl -s -o /dev/null -w '%{http_code}\n' -X POST "http://127.0.0.1:$PORT/v1/proof?nonce=$N"
echo "== 3 an authenticated route without a token"
printf '/v1/health no token -> '; curl -s -o /dev/null -w '%{http_code}\n' "http://127.0.0.1:$PORT/v1/health"
echo "== 4 the real command-line client against the real backend"
$PY -c "import sys;sys.argv=['agent-for-research','doctor'];from zotero_research.cli import main;main()" 2>&1 | cut -c1-400 | head -12
$PY -c "import sys;sys.argv=['agent-for-research','--profile','verifyprofile01','doctor'];from zotero_research.cli import main;main()" 2>&1 | cut -c1-500 | head -14
printf '/v1/health with the pairing token -> '; $PY -c "
import json,urllib.request as u
t=json.load(open('$ZRA_HOME/pairing.json'))['token']
r=u.build_opener(u.ProxyHandler({})).open(u.Request('http://127.0.0.1:$PORT/v1/health',headers={'Authorization':'Bearer '+t}))
d=json.load(r);print(r.status,{k:d[k] for k in list(d)[:4]})"
echo "== 5 backend dies, another process takes the port, endpoint.json left stale"
cp $ZRA_HOME/endpoint.json $V/endpoint.stale
kill $BPID; wait $BPID 2>/dev/null
$PY - $PORT $V/squatter.log <<'EOF' &
import sys,json
from http.server import BaseHTTPRequestHandler,HTTPServer
port,log=int(sys.argv[1]),sys.argv[2]
class H(BaseHTTPRequestHandler):
    def _h(self):
        open(log,'a').write(json.dumps({'method':self.command,'path':self.path.split('?')[0],'has_authorization':'authorization' in {k.lower() for k in self.headers}})+'\n')
        b=json.dumps({'proof':'0'*64,'status':'ok'}).encode()
        self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(b)));self.end_headers();self.wfile.write(b)
    do_GET=do_POST=_h
    def log_message(self,*a):pass
HTTPServer(('127.0.0.1',port),H).serve_forever()
EOF
SPID=$!
: > $V/squatter.log; sleep 1
$PY -c "
import json,os;d=json.load(open('$V/endpoint.stale'));d['pid']=$SPID;json.dump(d,open('$ZRA_HOME/endpoint.json','w'))"
for c in doctor; do
  $PY -c "import sys;sys.argv=['agent-for-research','--profile','verifyprofile01','$c'];from zotero_research.cli import main;main()" 2>&1 | tail -2 | cut -c1-260; echo "exit=$?"
done
echo "-- what the impostor received:"; cat $V/squatter.log
echo "-- any request with Authorization: $(grep -c '"has_authorization": true' $V/squatter.log)"
kill $SPID 2>/dev/null
echo "== backend log tail"; tail -5 $V/backend.log | cut -c1-200
