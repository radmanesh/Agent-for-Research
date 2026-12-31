#!/bin/bash
# Runtime check of the SEC-002 change: the legacy developer UI with Gradio, on its real port.
P=/private/tmp/claude-501/s/435816368996/scratchpad/preflight
V=/private/tmp/claude-501/s/435816368996/scratchpad/verify
PY=$P/venv/bin/python
U=http://127.0.0.1:7860
if curl -s -o /dev/null --max-time 2 $U/; then echo "port 7860 already in use by something else: not starting"; exit 3; fi
export HOME=$V/uihome ZRA_HOME=$V/uizra PYTHONPATH=$P/pypdf72:$P/src/backend/src
export TIKTOKEN_CACHE_DIR=$P/tiktoken-cache NO_PROXY=127.0.0.1 no_proxy=127.0.0.1 GRADIO_ANALYTICS_ENABLED=False ANONYMIZED_TELEMETRY=False
PROBE=$($PY -c "import secrets;print(secrets.token_urlsafe(40))")
export THESIS_RESEARCH_UI_PROBE=$PROBE
rm -rf $V/uihome $V/uizra $V/work; mkdir -p $V/uihome $V/uizra $V/work; cd $V/work
$PY -m thesis_research.serve > $V/ui.log 2>&1 &
UPID=$!
for i in $(seq 1 120); do c=$(curl -s -o /dev/null -w '%{http_code}' --max-time 2 $U/); [ "$c" != "000" ] && break; kill -0 $UPID 2>/dev/null || break; sleep 0.5; done
echo "ui pid=$UPID first status=$c"
if ! kill -0 $UPID 2>/dev/null; then echo "SERVER EXITED"; tail -25 $V/ui.log | cut -c1-220; exit 1; fi
PAGE=$(sed -n 's/^Open this file in your browser (works once): //p' $V/ui.log)
echo "== 1 what the server printed (the secret must not be in it)"
sed 's/[A-Za-z0-9_-]\{32,\}/<LONG-STRING>/g' $V/ui.log | head -5 | cut -c1-200
echo "long strings printed to the terminal: $(grep -cE '[A-Za-z0-9_-]{40,}' $V/ui.log)"
echo "== 2 launch file and folder permissions"
stat -f '%Sp %N' "$PAGE" "$(dirname "$PAGE")" | sed "s#$(dirname "$(dirname "$PAGE")")#<tmp>#"
ps -o command= -p $UPID | grep -c 'token=' | sed 's/^/process command line contains token=: /'
echo "== 3 no secret: every door closed"
for path in / /workspace /gradio_api/info /config /api/conversations; do printf '%-22s -> ' $path; curl -s -o /dev/null -w '%{http_code}\n' $U$path; done
printf 'wrong token            -> '; curl -s -o /dev/null -w '%{http_code}\n' "$U/?token=$($PY -c 'import secrets;print(secrets.token_urlsafe(32))')"
printf 'Host: evil.example     -> '; curl -s -o /dev/null -w '%{http_code}\n' -H 'Host: evil.example:7860' $U/
echo "== 4 readiness probe secret: one path only"
printf 'GET /workspace/ready   -> '; curl -s -o /dev/null -w '%{http_code}\n' -H "Authorization: Bearer $PROBE" $U/workspace/ready
printf 'GET / with probe       -> '; curl -s -o /dev/null -w '%{http_code}\n' -H "Authorization: Bearer $PROBE" $U/
printf 'POST ready with probe  -> '; curl -s -o /dev/null -w '%{http_code}\n' -X POST -H "Authorization: Bearer $PROBE" $U/workspace/ready
echo "== 5 redeem the launch link once"
LINK=$(grep -o 'http://127.0.0.1:7860/?token=[A-Za-z0-9_-]*' "$PAGE" | head -1)
BOOT=${LINK##*token=}
printf 'bootstrap as Bearer    -> '; curl -s -o /dev/null -w '%{http_code}\n' -H "Authorization: Bearer $BOOT" $U/
printf 'POST with the link     -> '; curl -s -o /dev/null -w '%{http_code}\n' -X POST "$LINK"
curl -s -D $V/redeem.hdr -o $V/redeem.body -c $V/jar "$LINK"
head -1 $V/redeem.hdr | tr -d '\r'
grep -i '^set-cookie\|^cache-control\|^referrer-policy' $V/redeem.hdr | tr -d '\r' | sed 's/=[A-Za-z0-9_-]\{20,\}/=<SESSION>/'
echo "body: $(cut -c1-200 $V/redeem.body)"
echo "bootstrap secret echoed in the response: $(cat $V/redeem.hdr $V/redeem.body | grep -c "$BOOT")"
printf 'second use of the link -> '; curl -s -o /dev/null -w '%{http_code}\n' "$LINK"
echo "launch file still on disk: $([ -e "$PAGE" ] && echo yes || echo no)"
echo "== 6 with the session cookie the real UI answers"
printf 'GET /                  -> '; curl -s -o $V/home.html -w '%{http_code}\n' -b $V/jar $U/
grep -o '<title>[^<]*</title>' $V/home.html | head -1; echo "page bytes: $(wc -c < $V/home.html), mentions gradio: $(grep -ci gradio $V/home.html)"
for path in /gradio_api/info /config; do printf '%-22s -> ' $path; curl -s -o /dev/null -w '%{http_code}\n' -b $V/jar $U$path; done
printf 'cookie + evil Origin POST -> '; curl -s -o /dev/null -w '%{http_code}\n' -b $V/jar -X POST -H 'Origin: https://evil.example' -H 'Content-Type: application/json' -d '{}' $U/gradio_api/queue/join
printf 'cookie + own Origin POST  -> '; curl -s -o /dev/null -w '%{http_code}\n' -b $V/jar -X POST -H 'Origin: http://127.0.0.1:7860' -H 'Content-Type: application/json' -d '{}' $U/gradio_api/queue/join
printf 'cookie + evil Host        -> '; curl -s -o /dev/null -w '%{http_code}\n' -b $V/jar -H 'Host: evil.example:7860' $U/
kill $UPID; wait $UPID 2>/dev/null
echo "== 7 after shutdown"; echo "launch folder left behind: $([ -e "$(dirname "$PAGE")" ] && ls -A "$(dirname "$PAGE")" | wc -l | tr -d ' ' || echo gone)"
grep -i "traceback\|error" $V/ui.log | head -5 | cut -c1-200
