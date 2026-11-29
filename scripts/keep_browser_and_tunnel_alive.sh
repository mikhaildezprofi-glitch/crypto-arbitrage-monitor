set -euo pipefail
umask 077

CLOUDFLARE_TUNNEL_TOKEN="${CLOUDFLARE_TUNNEL_TOKEN:-}"
CLOUDFLARE_TUNNEL_HOSTNAME="${CLOUDFLARE_TUNNEL_HOSTNAME:-}"
if [ -n "$CLOUDFLARE_TUNNEL_TOKEN" ] && [ -z "$CLOUDFLARE_TUNNEL_HOSTNAME" ]; then
  echo "CLOUDFLARE_TUNNEL_HOSTNAME_REQUIRED_FOR_NAMED_TUNNEL"
  exit 1
fi
if [ -n "$CLOUDFLARE_TUNNEL_HOSTNAME" ] && [[ ! "$CLOUDFLARE_TUNNEL_HOSTNAME" =~ ^[A-Za-z0-9.-]+$ ]]; then
  echo "CLOUDFLARE_TUNNEL_HOSTNAME_INVALID"
  exit 1
fi

ACCESS_TOKEN="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
VNC_PASSWORD="$(python3 -c 'import secrets,string; print("".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(8)))')"
printf '%s\n' "$VNC_PASSWORD" > /tmp/eid-vnc-password
chmod 600 /tmp/eid-vnc-password

sudo tee /etc/nginx/sites-available/eid-browser >/dev/null <<'NGINX'
map $http_upgrade $connection_upgrade {
  default upgrade;
  '' close;
}
server {
  listen 8080;
  server_name _;
  location ^~ /ACCESS_TOKEN_PLACEHOLDER/ {
    rewrite ^/ACCESS_TOKEN_PLACEHOLDER/(.*)$ /$1 break;
    proxy_pass http://127.0.0.1:6080;
    proxy_http_version 1.1;
    proxy_set_header Upgrade $http_upgrade;
    proxy_set_header Connection $connection_upgrade;
    proxy_set_header Host $host;
    proxy_read_timeout 3600s;
    proxy_send_timeout 3600s;
    proxy_buffering off;
  }
  location / { return 404; }
}
NGINX
sudo sed -i "s/ACCESS_TOKEN_PLACEHOLDER/$ACCESS_TOKEN/g" /etc/nginx/sites-available/eid-browser

sudo tee /usr/share/novnc/token-vnc.html >/dev/null <<'HTML'
<!doctype html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1">
<title>Private E-ID browser</title>
<style>
html,body,#screen{width:100%;height:100%;margin:0;background:#111;overflow:hidden}
#status{position:fixed;top:8px;left:8px;color:white;background:#222c;padding:6px 9px;border-radius:6px;font:14px sans-serif;z-index:3}
#tools{position:fixed;right:10px;top:8px;z-index:4}
#keyboardToggle{padding:10px 14px;border:0;border-radius:8px;background:#2463eb;color:white;font-size:15px}
#mobileInput{display:none;position:fixed;left:8px;right:8px;bottom:8px;width:calc(100% - 32px);height:44px;box-sizing:border-box;padding:8px 12px;border:2px solid #2463eb;border-radius:8px;background:white;color:#111;font-size:18px;z-index:5}
#mobileInput.visible{display:block}
</style></head>
<body><div id="status">Connecting to remote browser…</div><div id="tools"><button id="keyboardToggle" type="button">⌨ Клавиатура</button></div><div id="screen"></div>
<input id="mobileInput" type="text" autocomplete="off" autocapitalize="off" spellcheck="false" placeholder="Нажмите здесь и вводите текст">
<script type="module">
import RFB from '/ACCESS_TOKEN_PLACEHOLDER/core/rfb.js';
const status = document.getElementById('status');
const keyboardToggle = document.getElementById('keyboardToggle');
const mobileInput = document.getElementById('mobileInput');
const rfb = new RFB(document.getElementById('screen'), 'wss://' + location.host + '/ACCESS_TOKEN_PLACEHOLDER/websockify');
rfb.scaleViewport = true;
rfb.resizeSession = true;
rfb.addEventListener('connect', () => { status.textContent = 'Connected'; });
rfb.addEventListener('disconnect', e => { status.textContent = 'Disconnected' + (e.detail.clean ? '' : ' (connection error)'); });
rfb.addEventListener('credentialsrequired', () => { rfb.sendCredentials({password: 'VNC_PASSWORD_PLACEHOLDER'}); });

// Android/iOS virtual keyboards do not reliably open for a canvas.
// This real input opens the device keyboard; its keystrokes are relayed
// to noVNC's canvas as keyboard events.
function canvas() { return document.querySelector('#screen canvas'); }
function sendKey(key, code, keyCode) {
  const target = canvas();
  if (!target) return;
  for (const type of ['keydown', 'keyup']) {
    target.dispatchEvent(new KeyboardEvent(type, {
      key, code, keyCode, which: keyCode, bubbles: true, cancelable: true
    }));
  }
}
mobileInput.addEventListener('input', () => {
  const value = mobileInput.value;
  for (const char of value) {
    const codePoint = char.codePointAt(0);
    sendKey(char, codePoint > 0xffff ? 'Unidentified' : 'Key' + char.toUpperCase(), codePoint);
  }
  mobileInput.value = '';
});
mobileInput.addEventListener('keydown', event => {
  const map = {
    Enter: ['Enter', 13], Backspace: ['Backspace', 8], Tab: ['Tab', 9],
    Escape: ['Escape', 27], ' ': [' ', 32],
    ArrowUp: ['ArrowUp', 38], ArrowDown: ['ArrowDown', 40],
    ArrowLeft: ['ArrowLeft', 37], ArrowRight: ['ArrowRight', 39]
  };
  if (map[event.key] && event.key !== ' ') {
    event.preventDefault();
    sendKey(event.key, event.key, map[event.key][1]);
  }
});
keyboardToggle.addEventListener('click', () => {
  mobileInput.classList.add('visible');
  mobileInput.focus();
});
mobileInput.addEventListener('blur', () => {
  // Keep the input available; the user can reopen the keyboard button.
});
</script></body></html>
HTML
          sudo sed -i "s/ACCESS_TOKEN_PLACEHOLDER/$ACCESS_TOKEN/g; s/VNC_PASSWORD_PLACEHOLDER/$VNC_PASSWORD/g" /usr/share/novnc/token-vnc.html
sudo rm -f /etc/nginx/sites-enabled/default
sudo ln -s /etc/nginx/sites-available/eid-browser /etc/nginx/sites-enabled/eid-browser
sudo nginx -t
sudo nginx

Xvfb :99 -screen 0 1440x900x24 -ac +extension RANDR >/tmp/xvfb.log 2>&1 &
XVFB_PID=$!

cleanup() {
  [ -n "${WEBSOCKIFY_PID:-}" ] && kill "$WEBSOCKIFY_PID" 2>/dev/null || true
  [ -n "${VNC_PID:-}" ] && kill "$VNC_PID" 2>/dev/null || true
  [ -n "${XVFB_PID:-}" ] && kill "$XVFB_PID" 2>/dev/null || true
  sudo nginx -s quit 2>/dev/null || true
  rm -f /tmp/eid-http-password /tmp/eid-vnc-password
}
trap cleanup EXIT

# Do not start x11vnc until Xvfb has completed initialization.
DISPLAY_READY=""
for i in $(seq 1 30); do
  if xdpyinfo -display :99 >/dev/null 2>&1; then DISPLAY_READY=yes; break; fi
  if ! kill -0 "$XVFB_PID" 2>/dev/null; then
    echo "XVFB_PROCESS_EXITED"
    cat /tmp/xvfb.log || true
    exit 1
  fi
  sleep 1
done
if [ -z "$DISPLAY_READY" ]; then
  echo "XVFB_DISPLAY_NOT_READY"
  cat /tmp/xvfb.log || true
  exit 1
fi
echo "XVFB_DISPLAY_HEALTHCHECK=OK"

x11vnc -display :99 -rfbport 5900 -forever -shared -repeat -noxdamage -passwdfile /tmp/eid-vnc-password >/tmp/x11vnc.log 2>&1 &
VNC_PID=$!

# Wait for the RFB listener itself, not merely for the noVNC web page.
VNC_READY=""
for i in $(seq 1 30); do
  if python3 -c 'import socket; s=socket.create_connection(("127.0.0.1",5900),timeout=1); s.close()' 2>/dev/null; then
    VNC_READY=yes
    break
  fi
  if ! kill -0 "$VNC_PID" 2>/dev/null; then
    echo "X11VNC_PROCESS_EXITED"
    tail -n 100 /tmp/x11vnc.log || true
    exit 1
  fi
  sleep 1
done
if [ -z "$VNC_READY" ]; then
  echo "X11VNC_LISTENER_NOT_READY"
  ss -ltnp '( sport = :5900 )' || true
  tail -n 100 /tmp/x11vnc.log || true
  exit 1
fi
echo "X11VNC_LISTENER_HEALTHCHECK=OK"

websockify --web=/usr/share/novnc 6080 127.0.0.1:5900 >/tmp/websockify.log 2>&1 &
WEBSOCKIFY_PID=$!
for i in $(seq 1 30); do
  if curl -fsS http://127.0.0.1:6080/vnc.html -o /dev/null; then break; fi
  sleep 1
done
curl -fsS http://127.0.0.1:6080/vnc.html -o /dev/null

LOCAL_PAGE_CODE="$(curl -sS --connect-timeout 3 --max-time 8 -o /dev/null -w '%{http_code}' "http://127.0.0.1:8080/$ACCESS_TOKEN/token-vnc.html" || true)"
if [ "$LOCAL_PAGE_CODE" != "200" ]; then
  echo "LOCAL_TOKEN_PAGE_HEALTHCHECK=FAILED status=$LOCAL_PAGE_CODE"
  exit 1
fi
echo "LOCAL_TOKEN_PAGE_HEALTHCHECK=OK"

# Confirm x11vnc is not merely running as a process: read its RFB banner.
python3 - <<'PY'
import socket, time
last_error = None
for attempt in range(20):
    try:
        with socket.create_connection(("127.0.0.1", 5900), timeout=3) as sock:
            sock.settimeout(3)
            banner = sock.recv(12)
        if banner.startswith(b"RFB "):
            print("LOCAL_VNC_RFB_HEALTHCHECK=OK")
            break
        raise RuntimeError("Unexpected VNC banner: %r" % (banner,))
    except Exception as exc:
        last_error = exc
        time.sleep(1)
else:
    print("LOCAL_VNC_RFB_HEALTHCHECK=FAILED reason=%s" % str(last_error)[:180])
    raise SystemExit(1)
PY

# Launch the downloaded Chromium executable directly. No Playwright
# browser/context/page objects are created; the user operates this
# ordinary visible browser through the noVNC desktop.
CHROMIUM_BIN="$(find "$HOME/.cache/ms-playwright" -type f -name chrome -perm -111 | head -n 1)"
if [ -z "$CHROMIUM_BIN" ]; then
  echo "STANDALONE_CHROMIUM_BINARY_NOT_FOUND"
  find "$HOME/.cache/ms-playwright" -maxdepth 4 -type f -name chrome -print || true
  exit 1
fi
echo "STANDALONE_CHROMIUM=$(basename "$(dirname "$CHROMIUM_BIN")")/chrome"
"$CHROMIUM_BIN" --version
: "${TARGET:?TARGET must be set}"
if [ "$TARGET" = "all" ] || [ "$TARGET" = "browser_tabs_only" ] || [ "$TARGET" = "auth_only" ] || [ "$TARGET" = "discovery_only" ]; then
  CHROMIUM_START_URL="https://sberkassa.site/exchange"
  EXTRA_START_URLS=("https://sberkassa.site/deals#tab-3" "https://storage.money/deals#tab-3")
  BRIDGE_SCRIPT="all"
elif [ "$TARGET" = "sberkassa_all" ]; then
  # Sequential Sberkassa flow: open only /exchange first.
  CHROMIUM_START_URL="https://sberkassa.site/exchange"
  EXTRA_START_URLS=()
  BRIDGE_SCRIPT="sberkassa_all"
elif [ "$TARGET" = "sberkassa" ]; then
  # Existing ERUB -> RUB deals collector. Keep its scope unchanged.
  CHROMIUM_START_URL="about:blank"
  BRIDGE_SCRIPT="scripts/sberkassa_chromium_probe.py"
elif [ "$TARGET" = "sberkassa_diagnostic" ]; then
  # The diagnostic attaches to a blank page, arms CDP, then opens /deals.
  # It does not open or inspect /exchange.
  CHROMIUM_START_URL="about:blank"
  BRIDGE_SCRIPT="scripts/sberkassa_diagnostic_runner.sh"
elif [ "$TARGET" = "sberkassa_exchange" ]; then
  # Separate authenticated /exchange discovery probe. It blocks all
  # non-GET requests and never changes page controls.
  CHROMIUM_START_URL="about:blank"
  BRIDGE_SCRIPT="scripts/sberkassa_exchange_chromium_probe.py"
else
  # Reuse the saved authenticated session first. The bridge opens the
  # normal account/E-ID route only if the protected offers page rejects it.
  CHROMIUM_START_URL="https://storage.money/deals#tab-3"
  BRIDGE_SCRIPT="scripts/money_storage_chromium_bridge.py"
fi
echo "BROWSER_TARGET=$TARGET"

# The encrypted profile is restored onto a fresh GitHub-hosted runner.
# Chromium's Singleton* symlinks can survive an earlier shutdown and
# contain the previous runner hostname/PID. They are not auth state.
# Never remove them while a browser using this profile is alive.
if pgrep -af '[c]hrome.*--user-data-dir=/tmp/eid-chromium-profile'; then
  echo "CHROMIUM_PROFILE_IN_USE_ON_CURRENT_RUNNER"
  exit 1
fi
for lock_name in SingletonLock SingletonCookie SingletonSocket; do
  lock_path="/tmp/eid-chromium-profile/$lock_name"
  if [ -L "$lock_path" ] || [ -e "$lock_path" ]; then
    rm -f -- "$lock_path"
    echo "CHROMIUM_STALE_PROFILE_LOCK_REMOVED=$lock_name"
  fi
done

CHROMIUM_START_ARGS=("$CHROMIUM_START_URL")
if [ "$TARGET" = "sberkassa_all" ]; then
  CHROMIUM_START_ARGS=("$CHROMIUM_START_URL")
elif [ "$TARGET" = "all" ] || [ "$TARGET" = "browser_tabs_only" ] || [ "$TARGET" = "auth_only" ] || [ "$TARGET" = "discovery_only" ]; then
  # Reopen the exact protected routes on every runner. Authentication is
  # carried by the encrypted Chromium profile; browser tab restore files
  # are not required and may not exist on headless CI runners.
  CHROMIUM_START_ARGS=("$CHROMIUM_START_URL" "${EXTRA_START_URLS[@]}")
  if [ "${CHROMIUM_PROFILE_RESTORED:-0}" = "1" ]; then
    echo "CHROMIUM_PROFILE_RESTORED=YES; OPENING_PROTECTED_ROUTES=YES"
  else
    if [ "$TARGET" = "sberkassa_all" ]; then
      echo "CHROMIUM_SESSION_RESTORE=FIRST_RUN_OPEN_EXCHANGE_ONLY"
    else
      echo "CHROMIUM_SESSION_RESTORE=FIRST_RUN_OPEN_THREE_TABS"
    fi
  fi
fi
# Start Chromium in a dedicated process group so all renderer/GPU children
# can be terminated together before the profile is archived.
setsid env DISPLAY=:99 "$CHROMIUM_BIN" \
  --no-sandbox \
  --disable-dev-shm-usage \
  --no-first-run \
  --no-default-browser-check \
  --password-store=basic \
  --remote-debugging-address=127.0.0.1 \
  --remote-debugging-port=9222 \
  --remote-allow-origins=* \
  --user-data-dir=/tmp/eid-chromium-profile \
  --window-size=1440,900 \
  "${CHROMIUM_START_ARGS[@]}" >/tmp/chromium.log 2>&1 &
BROWSER_PID=$!

CDP_READY=""
for i in $(seq 1 60); do
  if curl -fsS --connect-timeout 2 --max-time 3 http://127.0.0.1:9222/json/version >/tmp/chromium-cdp-version.json; then
    CDP_READY=yes
    break
  fi
  if ! kill -0 "$BROWSER_PID" 2>/dev/null; then
    echo "STANDALONE_CHROMIUM_EXITED"
    tail -n 100 /tmp/chromium.log || true
    exit 1
  fi
  sleep 1
done
if [ -z "$CDP_READY" ]; then
  echo "STANDALONE_CHROMIUM_CDP_NOT_READY"
  tail -n 100 /tmp/chromium.log || true
  exit 1
fi
echo "STANDALONE_CHROMIUM_HEALTHCHECK=OK"

if [ "$TARGET" = "sberkassa_all" ]; then
  # A restored Chromium profile may contain tabs from a previous run.
  # Enforce an exchange-only starting state before any collector attaches.
  python3 - <<'PY'
import json, time, urllib.request
from urllib.parse import quote, urlparse
base = "http://127.0.0.1:9222"
expected = "https://sberkassa.site/exchange"
def pages():
    with urllib.request.urlopen(base + "/json/list", timeout=5) as response:
        return [p for p in json.load(response) if p.get("type") == "page" and p.get("id")]
def matches(url):
    actual, wanted = urlparse(url or ""), urlparse(expected)
    return actual.hostname == wanted.hostname and actual.path.rstrip("/") == wanted.path.rstrip("/")
page = next((p for p in pages() if matches(p.get("url"))), None)
if page is None:
    request = urllib.request.Request(base + "/json/new?" + quote(expected, safe=":/?=&"), method="PUT")
    with urllib.request.urlopen(request, timeout=8) as response:
        target_id = json.load(response)["id"]
    for _ in range(20):
        time.sleep(1)
        page = next((p for p in pages() if p.get("id") == target_id), None)
        if page and matches(page.get("url")):
            break
if not page or not matches(page.get("url")):
    raise SystemExit("SBERKASSA_EXCHANGE_TAB_OPEN_FAILED")
for other in pages():
    if other["id"] == page["id"]:
        continue
    try:
        urllib.request.urlopen(base + "/json/close/" + quote(other["id"], safe=""), timeout=3).read()
    except Exception:
        pass
remaining = pages()
if len(remaining) != 1 or not matches(remaining[0].get("url")):
    raise SystemExit("SBERKASSA_EXCHANGE_ONLY_START_STATE_NOT_CONFIRMED")
print("SBERKASSA_INITIAL_EXCHANGE_TAB_ONLY=VERIFIED", flush=True)
print("SBERKASSA_DEALS_TAB_DEFERRED_UNTIL_EXCHANGE_COMPLETE=YES", flush=True)
PY
fi

if [ "$TARGET" = "all" ] || [ "$TARGET" = "browser_tabs_only" ] || [ "$TARGET" = "auth_only" ] || [ "$TARGET" = "discovery_only" ]; then
  # Reuse Chromium's existing startup pages whenever possible. Never close every
# page target: doing so can make Chromium exit and drop the CDP listener.
# Extra restored pages are closed only after all required targets exist.
python3 - <<'PY'
import json, os, time, urllib.request
from urllib.parse import quote, urlparse

base = "http://127.0.0.1:9222"
if os.environ.get("TARGET") == "sberkassa_all":
    urls = [
        "https://sberkassa.site/exchange",
        "https://sberkassa.site/deals#tab-3",
    ]
else:
    urls = [
        "https://sberkassa.site/exchange",
        "https://sberkassa.site/deals#tab-3",
        "https://storage.money/deals#tab-3",
    ]

def pages():
    with urllib.request.urlopen(base + "/json/list", timeout=5) as response:
        return [item for item in json.load(response)
                if item.get("type") == "page" and item.get("id")]

def destination_matches(actual_url, expected_url):
    actual = urlparse(actual_url or "")
    expected = urlparse(expected_url)
    return (
        actual.hostname,
        actual.path.rstrip("/") or "/",
        actual.fragment,
    ) == (
        expected.hostname,
        expected.path.rstrip("/") or "/",
        expected.fragment,
    )

def create(url):
    request = urllib.request.Request(
        base + "/json/new?" + quote(url, safe=":/?=&"),
        method="PUT",
    )
    with urllib.request.urlopen(request, timeout=8) as response:
        return json.load(response)["id"]

targets = {}
for url in urls:
    matching = next(
        (page for page in pages() if destination_matches(page.get("url"), url)),
        None,
    )
    target_id = matching["id"] if matching else None

    if target_id:
        print(f"STARTUP_TAB_REUSED url={url} target_id={target_id}", flush=True)
    else:
        target_id = create(url)
        page = None
        for _ in range(20):
            time.sleep(1)
            page = next((item for item in pages()
                         if item["id"] == target_id), None)
            if page and destination_matches(page.get("url"), url):
                break
        if not page or not destination_matches(page.get("url"), url):
            raise SystemExit(
                f"STARTUP_TAB_NAVIGATION_FAILED url={url} "
                f"actual={page.get('url', '<missing>') if page else '<missing>'}"
            )
        print(f"STARTUP_TAB_CREATED url={url} target_id={target_id}", flush=True)

    targets[url] = target_id

# Validate every required destination before closing unrelated restored tabs.
live = {page["id"]: page for page in pages()}
expected_count = 2 if os.environ.get("TARGET") == "sberkassa_all" else 3
if len(set(targets.values())) != expected_count or not set(targets.values()).issubset(live):
    raise SystemExit("STARTUP_TAB_TARGET_IDS_NOT_UNIQUE_OR_MISSING")

for url, target_id in targets.items():
    actual_url = live[target_id].get("url", "")
    if not destination_matches(actual_url, url):
        raise SystemExit(
            f"STARTUP_TAB_FINAL_DESTINATION_MISMATCH expected={url} actual={actual_url}"
        )

for page in live.values():
    if page["id"] in targets.values():
        continue
    try:
        urllib.request.urlopen(
            base + "/json/close/" + quote(page["id"], safe=""),
            timeout=3,
        ).read()
    except Exception as error:
        print(
            f"STARTUP_EXTRA_TAB_CLOSE_WARNING id={page['id']} "
            f"reason={type(error).__name__}",
            flush=True,
        )

# Confirm the required pages remain live and CDP is still answering.
time.sleep(1)
final_pages = {page["id"]: page for page in pages()}
if not set(targets.values()).issubset(final_pages):
    raise SystemExit("STARTUP_TAB_TARGET_CLOSED_UNEXPECTEDLY")
with urllib.request.urlopen(base + "/json/version", timeout=5) as response:
    json.load(response)

with open("/tmp/shared-browser-targets.json", "w", encoding="utf-8") as handle:
    json.dump(targets, handle)

if expected_count == 3:
    print("SHARED_CHROMIUM_THREE_TARGET_TABS=VERIFIED")
    print("SHARED_CHROMIUM_DISTINCT_TARGET_IDS=3")
else:
    print("SBERKASSA_TWO_TARGET_TABS=VERIFIED")
    print("SBERKASSA_DISTINCT_TARGET_IDS=2")
print("SHARED_CHROMIUM_CDP_AFTER_TAB_SETUP=HEALTHY")
PY
fi

# Collectors attach to separate tabs in one Chromium process and share one provider profile.
if [ "$TARGET" = "sberkassa_all" ]; then
  rm -f /tmp/sberkassa-sell-status /tmp/sberkassa-exchange-status
  rm -f session-authenticated.txt sberkassa-profile-ready.txt
  SBERKASSA_EXCHANGE_STATUS_FILE=/tmp/sberkassa-exchange-status \
    python3 scripts/sberkassa_exchange_chromium_probe.py >/tmp/sberkassa-exchange-browser.log 2>&1 &
  SBERKASSA_EXCHANGE_PID=$!
  SBERKASSA_SELL_PID=""
  SBERKASSA_DEALS_STARTED=0
  BRIDGE_PID="$SBERKASSA_EXCHANGE_PID"
  echo "CHROMIUM_SINGLE_PROCESS=YES PID=$BROWSER_PID"
  echo "CHROMIUM_SHARED_PROFILE=SBERKASSA_ONLY"
  echo "SBERKASSA_SEQUENCE=EXCHANGE_FIRST_DEALS_AFTER_RATE"
  echo "CHROMIUM_INITIAL_TABS=1"
elif [ "$TARGET" = "all" ]; then
  MONEY_STORAGE_STATUS_FILE=/tmp/money-storage-status \
    python3 scripts/money_storage_chromium_bridge.py >/tmp/money-storage-browser.log 2>&1 &
  MONEY_PID=$!
  SBERKASSA_STATUS_FILE=/tmp/sberkassa-sell-status \
    python3 scripts/sberkassa_chromium_probe.py >/tmp/sberkassa-sell-browser.log 2>&1 &
  SBERKASSA_SELL_PID=$!
  SBERKASSA_EXCHANGE_STATUS_FILE=/tmp/sberkassa-exchange-status \
    python3 scripts/sberkassa_exchange_chromium_probe.py >/tmp/sberkassa-exchange-browser.log 2>&1 &
  SBERKASSA_EXCHANGE_PID=$!
  BRIDGE_PID="$MONEY_PID $SBERKASSA_SELL_PID $SBERKASSA_EXCHANGE_PID"
  echo "CHROMIUM_SINGLE_PROCESS=YES PID=$BROWSER_PID"
  echo "CHROMIUM_SHARED_PROFILE=YES"
  echo "CHROMIUM_EXPECTED_TABS=3"
elif [ "$TARGET" = "browser_tabs_only" ]; then
  echo "BROWSER_TABS_ONLY=YES; quote collectors are disabled"
  BRIDGE_PID=""
elif [ "$TARGET" = "auth_only" ]; then
  echo "THREE_TAB_AUTH_THEN_COLLECT=YES"
  if [ "${COLLECTION_EVENT_NAME:-}" = "schedule" ]; then
    SHARED_AUTH_TIMEOUT_SECONDS=120 SHARED_AUTH_STATUS_FILE=/tmp/shared-browser-auth-status \
      python3 scripts/shared_browser_auth_probe.py >/tmp/shared-browser-auth.log 2>&1 &
    echo "SCHEDULED_SESSION_CHECK=NONINTERACTIVE_120_SECONDS"
  else
    SHARED_AUTH_TIMEOUT_SECONDS=1800 SHARED_AUTH_STATUS_FILE=/tmp/shared-browser-auth-status \
      python3 scripts/shared_browser_auth_probe.py >/tmp/shared-browser-auth.log 2>&1 &
  fi
  BRIDGE_PID=$!
elif [ "$TARGET" = "discovery_only" ]; then
  python3 scripts/protected_pages_discovery.py >/tmp/discovery-browser.log 2>&1 &
elif [ "$TARGET" = "money_storage_auth" ]; then
  python3 scripts/money_storage_session_persistence.py >/tmp/eid-browser.log 2>&1 &
elif [ "$TARGET" = "money_storage" ] && [ "$INSPECT_CURRENCY_FORM" = "true" ]; then
  MONEY_STORAGE_FORM_INSPECTION=1 python3 "$BRIDGE_SCRIPT" >/tmp/eid-browser.log 2>&1 &
elif [ "$TARGET" = "sberkassa_diagnostic" ]; then
  SBERKASSA_STATUS_FILE=/tmp/eid-auth-status \
    bash "$BRIDGE_SCRIPT" >/tmp/sberkassa-diagnostic-browser.log 2>&1 &
elif [ "$TARGET" = "sberkassa" ] && [ "$COLLECTION_EVENT_NAME" = "push" ]; then
  # Push-triggered test uses the previously saved session only. If it
  # expired, fail closed instead of waiting for a manual login.
  SBERKASSA_NONINTERACTIVE=1 python3 "$BRIDGE_SCRIPT" >/tmp/eid-browser.log 2>&1 &
else
  # Default Money Storage mode is the original authenticated, read-only
  # quote capture. Access-only diagnostics require an explicit input.
  python3 "$BRIDGE_SCRIPT" >/tmp/eid-browser.log 2>&1 &
fi
BRIDGE_PID=$!


curl -fsSL --retry 5 --retry-all-errors --retry-delay 2 \
  https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64 \
  -o /tmp/cloudflared
sudo install -m 0755 /tmp/cloudflared /usr/local/bin/cloudflared
TUNNEL_PID=""

cleanup_all() {
  local shutdown_failed=0
  # Stop each collector independently and preserve its own status/log result.
  if [ "$TARGET" = "all" ] || [ "$TARGET" = "sberkassa_all" ] || { [ "$TARGET" = "auth_only" ] && [ "${AUTH_COLLECTIONS_STARTED:-0}" = "1" ]; }; then
    for pid in "${MONEY_PID:-}" "${SBERKASSA_SELL_PID:-}" "${SBERKASSA_EXCHANGE_PID:-}"; do
      [ -n "$pid" ] && kill -TERM "$pid" 2>/dev/null || true
    done
    for pid in "${MONEY_PID:-}" "${SBERKASSA_SELL_PID:-}" "${SBERKASSA_EXCHANGE_PID:-}"; do
      [ -n "$pid" ] && wait "$pid" 2>/dev/null || true
    done
  else
    if [ -n "${BRIDGE_PID:-}" ]; then
      kill -TERM "$BRIDGE_PID" 2>/dev/null || true
      wait "$BRIDGE_PID" 2>/dev/null || true
    fi
  fi

  # Chromium is multi-process. Stop its dedicated process group, not just
  # the browser leader, or renderer/GPU children can retain the profile lock.
  kill -TERM -- "-$BROWSER_PID" 2>/dev/null || true
  for attempt in $(seq 1 30); do
    if ! kill -0 -- "-$BROWSER_PID" 2>/dev/null; then break; fi
    sleep 1
  done
  if kill -0 -- "-$BROWSER_PID" 2>/dev/null; then
    echo "CHROMIUM_GRACEFUL_SHUTDOWN_TIMEOUT=YES"
    kill -KILL -- "-$BROWSER_PID" 2>/dev/null || true
    shutdown_failed=1
  fi
  wait "$BROWSER_PID" 2>/dev/null || true
  for attempt in $(seq 1 10); do
    if ! pgrep -af '[c]hrome.*--user-data-dir=/tmp/eid-chromium-profile' >/dev/null; then break; fi
    sleep 1
  done
  if pgrep -af '[c]hrome.*--user-data-dir=/tmp/eid-chromium-profile' >/dev/null; then
    echo "CHROMIUM_PROFILE_PROCESS_REMAINS=YES"
    pgrep -af '[c]hrome.*--user-data-dir=/tmp/eid-chromium-profile' || true
    shutdown_failed=1
  else
    printf '%s\n' "CHROMIUM_CLOSED_AND_PROFILE_FLUSHED" > chromium-profile-shutdown.txt
    sync
    echo "CHROMIUM_PROFILE_SHUTDOWN_VERIFIED=YES"
  fi

  if [ -n "${TUNNEL_PID:-}" ]; then
    kill -TERM "$TUNNEL_PID" 2>/dev/null || true
    wait "$TUNNEL_PID" 2>/dev/null || true
  fi
  cleanup
  if [ "$shutdown_failed" -ne 0 ]; then return 1; fi
}
trap cleanup_all EXIT

TUNNEL_URL=""
if [ -n "$CLOUDFLARE_TUNNEL_TOKEN" ]; then
  TUNNEL_URL="https://$CLOUDFLARE_TUNNEL_HOSTNAME"
  cloudflared tunnel --no-autoupdate run --token "$CLOUDFLARE_TUNNEL_TOKEN" >/tmp/cloudflared.log 2>&1 &
  TUNNEL_PID=$!
  echo "CLOUDFLARE_NAMED_TUNNEL_START=YES"
else
  echo "CLOUDFLARE_NAMED_TUNNEL_NOT_CONFIGURED; using temporary Quick Tunnel fallback"
  for tunnel_attempt in 1 2 3; do
    : > /tmp/cloudflared.log
    cloudflared tunnel --no-autoupdate --url http://127.0.0.1:8080 >/tmp/cloudflared.log 2>&1 &
    TUNNEL_PID=$!
    for i in $(seq 1 60); do
      TUNNEL_URL="$(grep -Eo 'https://[a-zA-Z0-9.-]+\.trycloudflare\.com' /tmp/cloudflared.log | head -n 1 || true)"
      if [ -n "$TUNNEL_URL" ]; then break; fi
      if ! kill -0 "$TUNNEL_PID" 2>/dev/null; then break; fi
      sleep 2
    done
    if [ -n "$TUNNEL_URL" ]; then
      echo "CLOUDFLARE_QUICK_TUNNEL_CREATED attempt=$tunnel_attempt"
      break
    fi
    wait "$TUNNEL_PID" 2>/dev/null || true
    TUNNEL_PID=""
    if grep -Eq 'status 429|HTTP 429| 429:' /tmp/cloudflared.log; then
      if [ "$tunnel_attempt" -lt 3 ]; then
        BACKOFF_SECONDS=$((tunnel_attempt * 30))
        echo "CLOUDFLARE_QUICK_TUNNEL_RATE_LIMITED retry=$((tunnel_attempt + 1))/3 backoff_seconds=$BACKOFF_SECONDS"
        sleep "$BACKOFF_SECONDS"
        continue
      fi
      echo "CLOUDFLARE_QUICK_TUNNEL_RATE_LIMIT_EXHAUSTED"
      tail -n 100 /tmp/cloudflared.log
      exit 1
    fi
    echo "CLOUDFLARED_EXITED_BEFORE_TUNNEL_URL attempt=$tunnel_attempt"
    tail -n 100 /tmp/cloudflared.log
    exit 1
  done
fi
if [ -z "$TUNNEL_URL" ]; then
  echo "TUNNEL_URL_NOT_CREATED"
  tail -n 100 /tmp/cloudflared.log
  exit 1
fi

PUBLIC_OK=""
for i in $(seq 1 90); do
  CODE="$(curl -sS --connect-timeout 8 --max-time 15 -o /dev/null -w '%{http_code}' "$TUNNEL_URL/$ACCESS_TOKEN/token-vnc.html" || true)"
  if [ "$CODE" = "200" ]; then PUBLIC_OK=yes; break; fi
  if ! kill -0 "$TUNNEL_PID" 2>/dev/null; then
    echo "CLOUDFLARED_EXITED_DURING_HEALTHCHECK"
    tail -n 100 /tmp/cloudflared.log
    exit 1
  fi
  echo "PUBLIC_TUNNEL_WAIT http=$CODE attempt=$i/90"
  sleep 2
done
if [ -z "$PUBLIC_OK" ]; then
  echo "PUBLIC_TUNNEL_HEALTHCHECK_FAILED"
  tail -n 100 /tmp/cloudflared.log
  exit 1
fi

echo "PUBLIC_TUNNEL_HEALTHCHECK=HTTP_200"

# Verify the actual WebSocket upgrade through Cloudflare and Nginx.
# A page-only HTTP 200 is not enough: it was the source of the
# misleading green health checks in the previous run.
WS_OK=""
for i in $(seq 1 10); do
  curl --http1.1 -sS -D /tmp/eid-ws-headers -o /dev/null --max-time 4 \
    -H "Connection: Upgrade" \
    -H "Upgrade: websocket" \
    -H "Sec-WebSocket-Version: 13" \
    -H "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==" \
    "$TUNNEL_URL/$ACCESS_TOKEN/websockify" || true
  if grep -qE '^HTTP/[0-9.]+ 101' /tmp/eid-ws-headers; then
    WS_OK=yes
    break
  fi
  echo "PUBLIC_WEBSOCKET_WAIT attempt=$i/10"
  cat /tmp/eid-ws-headers || true
  sleep 2
done
if [ -z "$WS_OK" ]; then
  echo "PUBLIC_WEBSOCKET_HEALTHCHECK_FAILED"
  tail -n 80 /tmp/websockify.log || true
  tail -n 80 /tmp/x11vnc.log || true
  exit 1
fi
echo "PUBLIC_WEBSOCKET_HEALTHCHECK=HTTP_101"

echo "REMOTE_BROWSER_URL=$TUNNEL_URL/$ACCESS_TOKEN/token-vnc.html"
echo "REMOTE_BROWSER_AUTH=automatic via temporary per-run access token"
echo "VNC_AUTH=automatic; credentials are not printed"
echo "Complete E-ID only in this remote browser. Treat the URL as a temporary secret."

# Forward only the browser's sanitized diagnostic lines into Actions logs.
# The browser process writes to a private file; without this relay its
# navigation and Cloudflare/E-ID diagnostics remain invisible.
# The shared auth_only/browser_tabs_only modes use dedicated logs, while the
# legacy diagnostics loop still tails this compatibility log. Create it before
# the first wc/grep/sed read so an intentionally unused log is an empty file,
# not a shell redirection error under set -e.
: > /tmp/eid-browser.log
BROWSER_LOG_LINES=0
# Some modes report through dedicated status files and never assign STATUS.
# Initialize it so the shared legacy status checks remain safe under set -u.
STATUS=""
echo "BROWSER_DIAGNOSTIC_STREAM=STARTED"
for i in $(seq 1 900); do
  if [ "$TARGET" = "sberkassa_diagnostic" ]; then
    DIAG_STATUS="$(cat /tmp/eid-auth-status 2>/dev/null || echo RUNNING)"
    echo "SBERKASSA_OFFERS_COLLECTOR_STATUS=$DIAG_STATUS"
    if [ "$DIAG_STATUS" = "SBERKASSA_CAPTURE_COMPLETE" ]; then
      if python3 -c 'import json; d=json.load(open("sberkassa-current-inspection.json")); p=d.get("pages",{}).get("deals_everyone_offers",{}); q=p.get("quote_validation",{}); raise SystemExit(0 if d.get("source")=="sberkassa.site" and d.get("read_only") is True and q.get("available") is True else 1)'; then
        printf '%s\n' sberkassa > session-authenticated.txt
        printf '%s\n' profile_ready > sberkassa-profile-ready.txt
        echo "SBERKASSA_OFFERS_ARTIFACT_VALIDATED=YES"
        echo "SBERKASSA_DIAGNOSTIC_AUTHENTICATED_PROFILE=VERIFIED"
        echo "SBERKASSA_DIAGNOSTIC_COMPLETE=YES"
        grep -E '^(SBERKASSA_SESSION=|SBERKASSA_SESSION_AUTHENTICATED=|SBERKASSA_PAGE_OFFERS |SBERKASSA_PAGE_DIRECTION_VALIDATED|SBERKASSA_ARTIFACT_WRITTEN=|SBERKASSA_CAPTURE_COMPLETE=)' /tmp/sberkassa-diagnostic-browser.log | tail -n 40 || true
        exit 0
      fi
      echo "SBERKASSA_OFFERS_ARTIFACT_VALIDATION_FAILED"
      cat /tmp/sberkassa-diagnostic-browser.log || true
      exit 1
    fi
    case "$DIAG_STATUS" in
      AUTH_TIMEOUT|SBERKASSA_CAPTURE_FAILED|SBERKASSA_CAPTURE_TIMEOUT)
        cat /tmp/sberkassa-diagnostic-browser.log || true
        exit 1
        ;;
    esac
    if ! kill -0 "$BRIDGE_PID" 2>/dev/null; then
      cat /tmp/sberkassa-diagnostic-browser.log || true
      echo "SBERKASSA_OFFERS_COLLECTOR_PROCESS_EXITED"
      exit 1
    fi
  elif [ "$TARGET" = "sberkassa_all" ]; then
    SX_STATUS="$(cat /tmp/sberkassa-exchange-status 2>/dev/null || echo WAITING)"
    SS_STATUS="$(cat /tmp/sberkassa-sell-status 2>/dev/null || echo NOT_STARTED)"
    echo "SBERKASSA_SEQUENTIAL_STATUS exchange=$SX_STATUS deals=$SS_STATUS stage=$SBERKASSA_DEALS_STARTED"
    if [ "$SX_STATUS" = "SBERKASSA_EXCHANGE_INSPECTION_COMPLETE" ] && [ "$SBERKASSA_DEALS_STARTED" = "0" ]; then
      wait "$SBERKASSA_EXCHANGE_PID" 2>/dev/null || true
      python3 - <<'PY'
import time, urllib.request, json
from urllib.parse import quote, urlparse
base = "http://127.0.0.1:9222"
expected = "https://sberkassa.site/deals#tab-3"
def pages():
    with urllib.request.urlopen(base + "/json/list", timeout=5) as response:
        return [p for p in json.load(response) if p.get("type") == "page" and p.get("id")]
def matches(url):
    actual, wanted = urlparse(url or ""), urlparse(expected)
    return (actual.hostname, actual.path.rstrip("/") or "/", actual.fragment) == (wanted.hostname, wanted.path.rstrip("/") or "/", wanted.fragment)
page = next((p for p in pages() if matches(p.get("url"))), None)
if page is None:
    request = urllib.request.Request(base + "/json/new?" + quote(expected, safe=":/?=&"), method="PUT")
    with urllib.request.urlopen(request, timeout=8) as response:
        target_id = json.load(response)["id"]
    for _ in range(30):
        time.sleep(1)
        page = next((p for p in pages() if p.get("id") == target_id), None)
        if page and matches(page.get("url")):
            break
if not page or not matches(page.get("url")):
    raise SystemExit("SBERKASSA_DEALS_TAB_OPEN_FAILED")
print("SBERKASSA_DEALS_TAB_OPENED_AFTER_EXCHANGE=YES", flush=True)
print("SBERKASSA_DEALS_TAB_URL_VERIFIED=YES", flush=True)
PY
      rm -f session-authenticated.txt sberkassa-profile-ready.txt
      SBERKASSA_STATUS_FILE=/tmp/sberkassa-sell-status \
        python3 scripts/sberkassa_chromium_probe.py >/tmp/sberkassa-sell-browser.log 2>&1 &
      SBERKASSA_SELL_PID=$!
      SBERKASSA_DEALS_STARTED=1
      echo "SBERKASSA_DEALS_COLLECTOR_STARTED_AFTER_EXCHANGE=YES"
    fi
    if [ "$SBERKASSA_DEALS_STARTED" = "1" ] && [ "$SS_STATUS" = "SBERKASSA_CAPTURE_COMPLETE" ]; then
      printf '%s\\n' sberkassa > session-authenticated.txt
      printf '%s\\n' profile_ready > sberkassa-profile-ready.txt
      echo "SBERKASSA_BOTH_COLLECTORS_COMPLETE=YES"
      echo "SBERKASSA_PROFILE_AUTHENTICATION_MARKER=VERIFIED"
      echo "SBERKASSA_PROFILE_SAVE_REQUIRES_BOTH_STAGES=YES"
      grep -hE '^(SBERKASSA_CAPTURE_|SBERKASSA_SESSION=|SBERKASSA_SESSION_AUTHENTICATED=|SBERKASSA_EXCHANGE_)' /tmp/sberkassa-sell-browser.log /tmp/sberkassa-exchange-browser.log | tail -n 160 || true
      exit 0
    fi
    case "$SX_STATUS" in
      SBERKASSA_EXCHANGE_SESSION_EXPIRED|SBERKASSA_EXCHANGE_WAITING_FOR_AUTH)
        echo "SBERKASSA_MANUAL_EID_REQUIRED=YES"
        echo "SBERKASSA_BROWSER_REMAINS_OPEN_FOR_MANUAL_AUTH=YES" ;;
      SBERKASSA_EXCHANGE_AUTH_TIMEOUT|SBERKASSA_EXCHANGE_SELECTION_TIMEOUT|SBERKASSA_EXCHANGE_RATE_NOT_NUMERIC_OR_PAIR_CHANGED|SBERKASSA_EXCHANGE_PROBE_FAILED|SBERKASSA_EXCHANGE_PROCESS_EXITED)
        echo "SBERKASSA_EXCHANGE_STAGE_FAILED=$SX_STATUS"; cat /tmp/sberkassa-exchange-browser.log || true; exit 1 ;;
    esac
    if [ "$SBERKASSA_DEALS_STARTED" = "1" ]; then
      case "$SS_STATUS" in
        SBERKASSA_CAPTURE_FAILED|SBERKASSA_CAPTURE_TIMEOUT|SBERKASSA_PROCESS_EXITED)
          echo "SBERKASSA_DEALS_STAGE_FAILED=$SS_STATUS"; cat /tmp/sberkassa-sell-browser.log || true; exit 1 ;;
      esac
      if ! kill -0 "$SBERKASSA_SELL_PID" 2>/dev/null && [ "$SS_STATUS" != "SBERKASSA_CAPTURE_COMPLETE" ]; then
        echo "SBERKASSA_DEALS_STAGE_PROCESS_EXITED"; cat /tmp/sberkassa-sell-browser.log || true; exit 1
      fi
    elif ! kill -0 "$SBERKASSA_EXCHANGE_PID" 2>/dev/null && [ "$SX_STATUS" != "SBERKASSA_EXCHANGE_INSPECTION_COMPLETE" ]; then
      echo "SBERKASSA_EXCHANGE_STAGE_PROCESS_EXITED"; cat /tmp/sberkassa-exchange-browser.log || true; exit 1
    fi
  elif [ "$TARGET" = "all" ]; then
    MS_STATUS="$(cat /tmp/money-storage-status 2>/dev/null || echo WAITING)"
    SS_STATUS="$(cat /tmp/sberkassa-sell-status 2>/dev/null || echo WAITING)"
    SX_STATUS="$(cat /tmp/sberkassa-exchange-status 2>/dev/null || echo WAITING)"
    echo "SHARED_BROWSER_TAB_STATUS money_storage=$MS_STATUS sberkassa_sell=$SS_STATUS sberkassa_exchange=$SX_STATUS"
    if [ "$MS_STATUS" = "OFFERS_READ_OK" ] && [ "$SS_STATUS" = "SBERKASSA_CAPTURE_COMPLETE" ] && [ "$SX_STATUS" = "SBERKASSA_EXCHANGE_INSPECTION_COMPLETE" ]; then
      echo "ALL_THREE_SHARED_BROWSER_TABS_COMPLETE=YES"
      # Promote the complete profile only after all three protected-page
      # collectors have independently completed their authenticated read.
      printf '%s\\n' money_storage sberkassa_deals sberkassa_exchange > session-authenticated.txt
      cp session-authenticated.txt shared-session-authenticated-tabs.txt
      printf '%s\\n' ALL_THREE_TABS_AUTHENTICATED > /tmp/shared-browser-auth-status
      echo "SHARED_PROFILE_AUTHENTICATION_MARKERS=ALL_THREE_VERIFIED"
      grep -hE '^(OFFERS_READ_OK|SBERKASSA_CAPTURE_|SBERKASSA_EXCHANGE_INSPECTION_COMPLETE=|SBERKASSA_EXCHANGE_DISPLAYED_RATE=|SBERKASSA_SESSION=|SBERKASSA_SESSION_AUTHENTICATED=)' /tmp/money-storage-browser.log /tmp/sberkassa-sell-browser.log /tmp/sberkassa-exchange-browser.log | tail -n 160 || true
      exit 0
    fi
    # A failure in one tab must not terminate the shared browser while
    # another protected tab is still waiting for the user's manual E-ID login.
    # Wait for every collector to reach a terminal state, then report failures.
    if ! kill -0 "$MONEY_PID" 2>/dev/null; then
      case "$MS_STATUS" in OFFERS_READ_OK|OFFERS_READ_FAILED|AUTH_REQUIRED|AUTH_TIMEOUT|MONEY_STORAGE_RETURN_TIMEOUT|MONEY_STORAGE_PROCESS_EXITED) ;; *) MS_STATUS="MONEY_STORAGE_PROCESS_EXITED";; esac
    fi
    if ! kill -0 "$SBERKASSA_SELL_PID" 2>/dev/null; then
      case "$SS_STATUS" in SBERKASSA_CAPTURE_COMPLETE|SBERKASSA_CAPTURE_FAILED|SBERKASSA_CAPTURE_TIMEOUT|AUTH_TIMEOUT|SBERKASSA_PROCESS_EXITED) ;; *) SS_STATUS="SBERKASSA_PROCESS_EXITED";; esac
    fi
    if ! kill -0 "$SBERKASSA_EXCHANGE_PID" 2>/dev/null; then
      case "$SX_STATUS" in SBERKASSA_EXCHANGE_INSPECTION_COMPLETE|SBERKASSA_EXCHANGE_AUTH_TIMEOUT|SBERKASSA_EXCHANGE_SELECTION_TIMEOUT|SBERKASSA_EXCHANGE_RATE_NOT_NUMERIC_OR_PAIR_CHANGED|SBERKASSA_EXCHANGE_PROBE_FAILED|SBERKASSA_EXCHANGE_PROCESS_EXITED) ;; *) SX_STATUS="SBERKASSA_EXCHANGE_PROCESS_EXITED";; esac
    fi
    MS_TERMINAL=0; SS_TERMINAL=0; SX_TERMINAL=0
    case "$MS_STATUS" in OFFERS_READ_OK|OFFERS_READ_FAILED|AUTH_REQUIRED|AUTH_TIMEOUT|MONEY_STORAGE_RETURN_TIMEOUT|MONEY_STORAGE_PROCESS_EXITED) MS_TERMINAL=1;; esac
    case "$SS_STATUS" in SBERKASSA_CAPTURE_COMPLETE|SBERKASSA_CAPTURE_FAILED|SBERKASSA_CAPTURE_TIMEOUT|AUTH_TIMEOUT|SBERKASSA_PROCESS_EXITED) SS_TERMINAL=1;; esac
    case "$SX_STATUS" in SBERKASSA_EXCHANGE_INSPECTION_COMPLETE|SBERKASSA_EXCHANGE_AUTH_TIMEOUT|SBERKASSA_EXCHANGE_SELECTION_TIMEOUT|SBERKASSA_EXCHANGE_RATE_NOT_NUMERIC_OR_PAIR_CHANGED|SBERKASSA_EXCHANGE_PROBE_FAILED|SBERKASSA_EXCHANGE_PROCESS_EXITED) SX_TERMINAL=1;; esac
    if [ "$MS_TERMINAL" = "1" ] && [ "$SS_TERMINAL" = "1" ] && [ "$SX_TERMINAL" = "1" ]; then
      echo "SHARED_BROWSER_ALL_COLLECTORS_TERMINAL=YES"
      echo "SHARED_BROWSER_FINAL_STATUS money_storage=$MS_STATUS sberkassa_deals=$SS_STATUS sberkassa_exchange=$SX_STATUS"
      grep -hE '^(OFFERS_READ_|SBERKASSA_CAPTURE_|SBERKASSA_SESSION=|SBERKASSA_SESSION_AUTHENTICATED=|SBERKASSA_EXCHANGE_)' /tmp/money-storage-browser.log /tmp/sberkassa-sell-browser.log /tmp/sberkassa-exchange-browser.log | tail -n 180 || true
      if [ "$MS_STATUS" = "OFFERS_READ_OK" ] && [ "$SS_STATUS" = "SBERKASSA_CAPTURE_COMPLETE" ] && [ "$SX_STATUS" = "SBERKASSA_EXCHANGE_INSPECTION_COMPLETE" ]; then
        printf '%s\\n' money_storage sberkassa_deals sberkassa_exchange > session-authenticated.txt
        cp session-authenticated.txt shared-session-authenticated-tabs.txt
        printf '%s\\n' ALL_THREE_TABS_AUTHENTICATED > /tmp/shared-browser-auth-status
        echo "SHARED_PROFILE_AUTHENTICATION_MARKERS=ALL_THREE_VERIFIED"
        exit 0
      fi
      echo "SHARED_BROWSER_FAILURES_RECORDED=YES"
      if [ -f sberkassa-diagnostic-report.json ]; then
        echo "SBERKASSA_DIAGNOSTIC_REPORT:"
        cat sberkassa-diagnostic-report.json
      fi
      exit 1
    fi
  elif [ "$TARGET" = "browser_tabs_only" ] || [ "$TARGET" = "auth_only" ]; then
    if [ "$TARGET" = "auth_only" ]; then
      AUTH_STATUS="$(cat /tmp/shared-browser-auth-status 2>/dev/null || echo WAITING_FOR_AUTH)"
      if [ "$AUTH_STATUS" = "ALL_THREE_TABS_AUTHENTICATED" ] && [ "${AUTH_COLLECTIONS_STARTED:-0}" != "1" ]; then
        cat /tmp/shared-browser-auth.log
        EXPECTED_MARKERS="$(printf '%s\n' money_storage sberkassa_deals sberkassa_exchange)"
        ACTUAL_MARKERS="$(LC_ALL=C sort -u session-authenticated.txt)"
        if [ "$ACTUAL_MARKERS" != "$EXPECTED_MARKERS" ]; then
          echo "AUTH_COLLECTION_START_BLOCKED: authenticated tab marker set is incomplete"
          exit 1
        fi
        cp session-authenticated.txt shared-session-authenticated-tabs.txt
        echo "SHARED_AUTH_MARKERS_PRESERVED=YES"
        echo "AUTH_PROFILE_SAVE_GATE=PASSED"
        echo "AUTH_COLLECTIONS_DEFERRED_UNTIL_PROFILE_IS_ENCRYPTED=YES"
        # Exit now. The EXIT trap gracefully closes Chromium, then the next
        # workflow steps archive, encrypt, verify and cache the profile.
        # Collectors run only after that cache save succeeds.
      fi
      if [ "$AUTH_STATUS" = "AUTH_TIMEOUT" ]; then
        cat /tmp/shared-browser-auth.log
        if [ "${COLLECTION_EVENT_NAME:-}" = "schedule" ]; then
          echo "SAVED_SESSION_INVALID_MANUAL_EID_REQUIRED=YES"
        fi
        exit 1
      fi
      if [ "$AUTH_STATUS" = "ALL_THREE_TABS_AUTHENTICATED" ]; then
        echo "AUTHENTICATED_PROFILE_READY_FOR_IMMEDIATE_SAVE=YES"
        exit 0
      fi
      if [ "${AUTH_COLLECTIONS_STARTED:-0}" = "1" ]; then
        MS_STATUS="$(cat /tmp/money-storage-status 2>/dev/null || echo WAITING)"
        SS_STATUS="$(cat /tmp/sberkassa-sell-status 2>/dev/null || echo WAITING)"
        SX_STATUS="$(cat /tmp/sberkassa-exchange-status 2>/dev/null || echo WAITING)"
        echo "AUTH_THEN_COLLECTION_STATUS money_storage=$MS_STATUS sberkassa_deals=$SS_STATUS sberkassa_exchange=$SX_STATUS"
        if [ "$MS_STATUS" = "OFFERS_READ_OK" ] && [ "$SS_STATUS" = "SBERKASSA_CAPTURE_COMPLETE" ] && [ "$SX_STATUS" = "SBERKASSA_EXCHANGE_INSPECTION_COMPLETE" ]; then
          echo "AUTH_THEN_COLLECTION_COMPLETE=YES"
          printf '%s\\n' "ALL_THREE_QUOTE_COLLECTORS_SUCCEEDED" > auth-collection-complete.txt
          grep -hE '^(OFFERS_READ_OK|SBERKASSA_CAPTURE_|SBERKASSA_EXCHANGE_INSPECTION_COMPLETE=|SBERKASSA_EXCHANGE_DISPLAYED_RATE=|SBERKASSA_SESSION=|SBERKASSA_SESSION_AUTHENTICATED=)' /tmp/money-storage-browser.log /tmp/sberkassa-sell-browser.log /tmp/sberkassa-exchange-browser.log | tail -n 160 || true
          exit 0
        fi
        case "$MS_STATUS" in OFFERS_READ_FAILED|AUTH_REQUIRED|AUTH_TIMEOUT) echo "MONEY_STORAGE_TAB_FAILED=$MS_STATUS"; cat /tmp/money-storage-browser.log; exit 1;; esac
        case "$SS_STATUS" in SBERKASSA_CAPTURE_FAILED|SBERKASSA_CAPTURE_TIMEOUT|AUTH_TIMEOUT) echo "SBERKASSA_DEALS_TAB_FAILED=$SS_STATUS"; cat /tmp/sberkassa-sell-browser.log; exit 1;; esac
        case "$SX_STATUS" in SBERKASSA_EXCHANGE_AUTH_TIMEOUT|SBERKASSA_EXCHANGE_SESSION_EXPIRED|SBERKASSA_EXCHANGE_SELECTION_TIMEOUT) echo "SBERKASSA_EXCHANGE_TAB_FAILED=$SX_STATUS"; cat /tmp/sberkassa-exchange-browser.log; exit 1;; esac
        if ! kill -0 "$MONEY_PID" 2>/dev/null && [ "$MS_STATUS" != "OFFERS_READ_OK" ]; then cat /tmp/money-storage-browser.log; exit 1; fi
        if ! kill -0 "$SBERKASSA_SELL_PID" 2>/dev/null && [ "$SS_STATUS" != "SBERKASSA_CAPTURE_COMPLETE" ]; then cat /tmp/sberkassa-sell-browser.log; exit 1; fi
        if ! kill -0 "$SBERKASSA_EXCHANGE_PID" 2>/dev/null && [ "$SX_STATUS" != "SBERKASSA_EXCHANGE_INSPECTION_COMPLETE" ]; then cat /tmp/sberkassa-exchange-browser.log; exit 1; fi
      elif ! kill -0 "$BRIDGE_PID" 2>/dev/null; then
        echo "SHARED_AUTH_PROBE_EXITED"
        cat /tmp/shared-browser-auth.log || true
        exit 1
      fi
    fi
    if ! kill -0 "$BROWSER_PID" 2>/dev/null; then
      echo "BROWSER_TABS_ONLY_CHROMIUM_EXITED"
      tail -n 80 /tmp/chromium.log || true
      exit 1
    fi
    if [ "$i" = "1" ]; then
      echo "BROWSER_TABS_ONLY_READY=YES"
      echo "BROWSER_TABS_ONLY_WAITING_FOR_MANUAL_VISUAL_CONFIRMATION"
    fi
  elif [ "$TARGET" = "discovery_only" ]; then
    if grep -q "^PROTECTED_PAGES_DISCOVERY_COMPLETE=YES$" /tmp/discovery-browser.log 2>/dev/null; then
      cat /tmp/discovery-browser.log
      echo "PROTECTED_PAGES_DISCOVERY_ARTIFACTS_READY=YES"
      exit 0
    fi
    if ! kill -0 "$BRIDGE_PID" 2>/dev/null; then
      cat /tmp/discovery-browser.log || true
      echo "PROTECTED_PAGES_DISCOVERY_PROCESS_FAILED"
      exit 1
    fi
  else
    STATUS="$(cat /tmp/eid-auth-status 2>/dev/null || echo WAITING_FOR_LOGIN)"
  fi
  if [ "$TARGET" != "all" ] && [ "$TARGET" != "sberkassa_all" ] && [ "$STATUS" = "FORM_INSPECTION_COMPLETE" ]; then
    echo "FORM_INSPECTION_COMPLETE: the page itself sent a request containing from=ECR&to=USDT; inspect PAGE_REQUEST for the exact endpoint and parameter location."
    grep -E "^(PAGE_DIAG deals_form=|PAGE_REQUEST |FORM_INSPECTION_READY)" /tmp/eid-browser.log | tail -n 120 || true
    exit 0
  fi
  if [ "$TARGET" != "all" ] && [ "$TARGET" != "sberkassa_all" ] && { [ "$STATUS" = "MONEY_STORAGE_RETURNED" ] || [ "$STATUS" = "MONEY_STORAGE_SESSION_CANDIDATE" ] || [ "$STATUS" = "AUTHENTICATED" ]; }; then
    echo "Money Storage authorization milestone completed: $STATUS"
    grep -E '^(EID_STATE=|CLOUDFLARE_STATE=|NAV=|PAGE_DIAG deals_form=|PAGE_REQUEST |FORM_INSPECTION_READY|MONEY_STORAGE_RETURNED |MONEY_STORAGE_SESSION_CANDIDATE )' /tmp/eid-browser.log | tail -n 120 || true
    exit 0
  fi
  if [ "$TARGET" = "sberkassa" ] && [ "$STATUS" = "SBERKASSA_CAPTURE_COMPLETE" ]; then
    # A standalone Sberkassa deals run is eligible to save its own authenticated
    # profile after the page capture completed. EXIT cleanup closes Chromium first.
    printf '%s\\n' sberkassa > session-authenticated.txt
    printf '%s\\n' profile_ready > sberkassa-profile-ready.txt
    echo "SBERKASSA_PROFILE_AUTHENTICATION_MARKER=VERIFIED"
    echo "SBERKASSA_PROFILE_SAVE_AFTER_CAPTURE=YES"
  fi
  if [ "$TARGET" != "all" ] && [ "$TARGET" != "sberkassa_all" ] && { [ "$STATUS" = "OFFERS_READ_OK" ] || [ "$STATUS" = "SBERKASSA_CAPTURE_COMPLETE" ] || [ "$STATUS" = "SBERKASSA_EXCHANGE_INSPECTION_COMPLETE" ]; }; then
    echo "Authenticated read-only browser inspection completed for target=$TARGET."
    echo "BROWSER_DIAGNOSTICS_FINAL:"
    tr -d '\000' < /tmp/eid-browser.log | grep -E '^(SESSION_REUSE_CHECK=|EID_HANDOFF=|EID_STATE=|CLOUDFLARE_STATE=|SBERKASSA_SESSION=|SBERKASSA_SESSION_AUTHENTICATED=|SESSION_REUSE_OR_EID_TIMEOUT=|SBERKASSA_CAPTURE_|SBERKASSA_EXCHANGE_|NAV=|HTTP_DIAG |REQUEST |QUOTE_FIELDS |PAGE_UPDATE_MARKERS |EXCHANGE_JSON )' | tail -n 160 || true
    exit 0
  fi
  if [ "$TARGET" != "all" ] && [ "$TARGET" != "sberkassa_all" ] && { [ "$STATUS" = "OFFERS_READ_FAILED" ] || [ "$STATUS" = "AUTH_TIMEOUT" ] || [ "$STATUS" = "MONEY_STORAGE_RETURN_TIMEOUT" ] || [ "$STATUS" = "SBERKASSA_CAPTURE_FAILED" ] || [ "$STATUS" = "SBERKASSA_CAPTURE_TIMEOUT" ] || [ "$STATUS" = "SBERKASSA_EXCHANGE_AUTH_TIMEOUT" ] || [ "$STATUS" = "SBERKASSA_EXCHANGE_SELECTION_TIMEOUT" ]; }; then
    echo "BROWSER_DIAGNOSTICS:"
    echo "BROWSER_TERMINAL_STATUS=$STATUS"
    # CDP page diagnostics can contain embedded NUL bytes. Strip them before
    # matching so grep does not switch to binary mode and hide the failure.
    tr -d '\000' < /tmp/eid-browser.log | grep -E 'OFFERS_READ_|AUTH_|SBERKASSA_|NAV=|REQUEST |QUOTE_FIELDS |PAGE_UPDATE_MARKERS |HTTP_DIAG ' | tail -n 160 || true
    exit 1
  fi
  if ! kill -0 "$TUNNEL_PID" 2>/dev/null; then
    echo "CLOUDFLARED_PROCESS_EXITED"
    tail -n 100 /tmp/cloudflared.log
    exit 1
  fi
  if ! kill -0 "$BROWSER_PID" 2>/dev/null; then
    echo "STANDALONE_CHROMIUM_PROCESS_EXITED"
    tail -n 100 /tmp/chromium.log || true
    exit 1
  fi
  if [ "$TARGET" != "all" ] && [ "$TARGET" != "sberkassa_all" ] && [ "$TARGET" != "browser_tabs_only" ] && [ "$TARGET" != "auth_only" ] && [ "$TARGET" != "discovery_only" ] && ! kill -0 "$BRIDGE_PID" 2>/dev/null; then
    echo "CHROMIUM_SESSION_BRIDGE_EXITED"
    tr -d '\000' < /tmp/eid-browser.log | tail -n 160 || true
    exit 1
  fi
  if [ $((i % 15)) -eq 0 ]; then
    CODE="$(curl -sS --connect-timeout 8 --max-time 15 -o /dev/null -w '%{http_code}' "$TUNNEL_URL/$ACCESS_TOKEN/token-vnc.html" || true)"
    WS_CODE="$(curl --http1.1 -sS -D /tmp/eid-ws-headers -o /dev/null --max-time 4 \
      -H "Connection: Upgrade" -H "Upgrade: websocket" \
      -H "Sec-WebSocket-Version: 13" \
      -H "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==" \
      "$TUNNEL_URL/$ACCESS_TOKEN/websockify" >/dev/null 2>&1 || true)"
    if grep -qE '^HTTP/[0-9.]+ 101' /tmp/eid-ws-headers; then WS_STATUS=101; else WS_STATUS=FAILED; fi
    echo "PUBLIC_TUNNEL_HEALTHCHECK interval=30s http=$CODE websocket=$WS_STATUS"
    if [ "$TARGET" = "auth_only" ]; then
      echo "SHARED_AUTH_DIAGNOSTICS_UPDATE:"
      tail -n 8 /tmp/shared-browser-auth.log 2>/dev/null || echo "SHARED_AUTH_PROBE_LOG_NOT_CREATED_YET"
    fi
    if [ "$TARGET" = "discovery_only" ]; then
      echo "DISCOVERY_DIAGNOSTICS_UPDATE:"
      tail -n 35 /tmp/discovery-browser.log 2>/dev/null || echo "DISCOVERY_PROCESS_LOG_NOT_CREATED_YET"
    fi
    if [ "$TARGET" = "all" ]; then
      for LOG in /tmp/money-storage-browser.log /tmp/sberkassa-sell-browser.log /tmp/sberkassa-exchange-browser.log; do
        echo "SHARED_TAB_LOG=$(basename "$LOG")"
        grep -E '^(INITIAL_NAVIGATION=|BROWSER_READY=|SESSION_REUSE_CHECK=|EID_HANDOFF=|SBERKASSA_SESSION=|SBERKASSA_SESSION_AUTHENTICATED=|OFFERS_READ_|SBERKASSA_CAPTURE_|SBERKASSA_EXCHANGE_|NAV=|HTTP_DIAG |REQUEST |PAGE_UPDATE_MARKERS |AUTH_REQUIRED|AUTH_TIMEOUT)' "$LOG" | tail -n 35 || true
      done
    fi
    CURRENT_BROWSER_LINES="$(wc -l < /tmp/eid-browser.log 2>/dev/null || echo 0)"
    if [ "$CURRENT_BROWSER_LINES" -gt "$BROWSER_LOG_LINES" ]; then
      echo "BROWSER_DIAGNOSTICS_UPDATE:"
      sed -n "$((BROWSER_LOG_LINES + 1)),${CURRENT_BROWSER_LINES}p" /tmp/eid-browser.log | tr -d '\000' | grep -E '^(INITIAL_NAVIGATION=|BROWSER_READY=|INITIAL_PAGE_TITLE=|SESSION_REUSE_CHECK=|EID_HANDOFF=|EID_STATE=|MONEY_STORAGE_RETURNED |MONEY_STORAGE_SESSION_CANDIDATE |CLOUDFLARE_STATE=|SBERKASSA_SESSION=|SBERKASSA_SESSION_AUTHENTICATED=|SESSION_REUSE_OR_EID_TIMEOUT=|NAV=|HTTP_DIAG |REQUEST |QUOTE_FIELDS |JSON_SCHEMA |PAGE_UPDATE_MARKERS |SBERKASSA_|CLOUDFLARE_CHALLENGE_DETECTED=|ACCESS_RESPONSE_CLASSIFICATION |PAGE_DIAG |BOT_OR_ACCESS_CHALLENGE_SUSPECTED=|AUTH_PROGRESS |AUTH_PAGE_STATE |ACCESS_DENIED_PAGE_SUSPECTED=|AUTH_RETURNED_TO_ACCOUNT|OFFERS_READ_|AUTH_TIMEOUT|MONEY_STORAGE_RETURN_TIMEOUT|PAGE_DIAG_UNAVAILABLE=|HTTP_DIAG_ERROR=)' || true
      BROWSER_LOG_LINES="$CURRENT_BROWSER_LINES"
    fi
    if [ "$CODE" != "200" ] || [ "$WS_STATUS" != "101" ]; then
      tail -n 30 /tmp/cloudflared.log || true
      cat /tmp/eid-ws-headers || true
      ss -ltnp '( sport = :5900 or sport = :6080 )' || true
      tail -n 40 /tmp/websockify.log || true
      tail -n 40 /tmp/x11vnc.log || true
    fi
  fi
  sleep 2
done
# If the manual E-ID handoff never completed within the interactive browser
# window, publish an explicit sanitized auth-wait report before cleanup.
if [ "$TARGET" = "all" ] || [ "$TARGET" = "sberkassa_all" ]; then
  FINAL_SS_STATUS="$(cat /tmp/sberkassa-sell-status 2>/dev/null || echo UNKNOWN)"
elif [ "$TARGET" = "sberkassa" ] || [ "$TARGET" = "sberkassa_diagnostic" ]; then
  FINAL_SS_STATUS="$(cat /tmp/eid-auth-status 2>/dev/null || echo UNKNOWN)"
else
  FINAL_SS_STATUS=""
fi
if [ "$TARGET" = "all" ] || [ "$TARGET" = "sberkassa_all" ]; then
  FINAL_SX_STATUS="$(cat /tmp/sberkassa-exchange-status 2>/dev/null || echo UNKNOWN)"
elif [ "$TARGET" = "sberkassa_exchange" ]; then
  FINAL_SX_STATUS="$(cat /tmp/eid-auth-status 2>/dev/null || echo UNKNOWN)"
else
  FINAL_SX_STATUS=""
fi
if [ ! -s sberkassa-diagnostic-report.json ] && [ "$FINAL_SS_STATUS" = "SBERKASSA_WAITING_FOR_LOGIN" ]; then
  python3 - <<'PY'
import json
from datetime import datetime, timezone
from pathlib import Path

report = {
    "schema_version": 1,
    "source": "sberkassa.site",
    "read_only": True,
    "captured_at_utc": datetime.now(timezone.utc).isoformat(),
    "status": "AUTH_REQUIRED",
    "phase": "authentication",
    "reason": "manual_login_not_completed_within_30_minute_browser_window",
    "details": {
        "manual_login_required": True,
        "browser_kept_open_during_wait": True,
        "quote_capture_started": False,
        "no_quote_saved": True,
    },
}
Path("sberkassa-diagnostic-report.json").write_text(
    json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
)
print("SBERKASSA_DIAGNOSTIC_REPORT_WRITTEN=sberkassa-diagnostic-report.json")
PY
elif [ ! -s sberkassa-diagnostic-report.json ] && [ "$FINAL_SS_STATUS" = "SBERKASSA_SESSION_AUTHENTICATED" ]; then
  python3 - <<'PY'
import json
from datetime import datetime, timezone
from pathlib import Path

report = {
    "schema_version": 1,
    "source": "sberkassa.site",
    "read_only": True,
    "captured_at_utc": datetime.now(timezone.utc).isoformat(),
    "status": "SBERKASSA_CAPTURE_TIMEOUT",
    "phase": "offers_capture",
    "reason": "authenticated_but_quote_capture_not_completed_within_30_minute_browser_window",
    "details": {
        "manual_login_required": False,
        "session_authenticated": True,
        "quote_capture_started": True,
        "no_quote_saved": True,
    },
}
Path("sberkassa-diagnostic-report.json").write_text(
    json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
)
print("SBERKASSA_DIAGNOSTIC_REPORT_WRITTEN=sberkassa-diagnostic-report.json")
PY
fi
if [ ! -s sberkassa-exchange-diagnostic-report.json ] && { [ "$FINAL_SX_STATUS" = "SBERKASSA_EXCHANGE_WAITING_FOR_AUTH" ] || [ "$FINAL_SX_STATUS" = "SBERKASSA_EXCHANGE_SESSION_EXPIRED" ]; }; then
  python3 - <<'PY'
import json
from datetime import datetime, timezone
from pathlib import Path

report = {
    "schema_version": 1,
    "source": "sberkassa.site",
    "page": "/exchange",
    "read_only": True,
    "captured_at_utc": datetime.now(timezone.utc).isoformat(),
    "status": "AUTH_REQUIRED",
    "phase": "authentication",
    "reason": "manual_login_not_completed_within_30_minute_browser_window",
    "details": {
        "manual_login_required": True,
        "browser_kept_open_during_wait": True,
        "quote_capture_started": False,
        "no_quote_saved": True,
    },
}
Path("sberkassa-exchange-diagnostic-report.json").write_text(
    json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
)
print("SBERKASSA_EXCHANGE_DIAGNOSTIC_REPORT_WRITTEN=sberkassa-exchange-diagnostic-report.json")
PY
elif [ ! -s sberkassa-exchange-diagnostic-report.json ] && [ "$FINAL_SX_STATUS" = "SBERKASSA_EXCHANGE_SESSION_AUTHENTICATED" ]; then
  python3 - <<'PY'
import json
from datetime import datetime, timezone
from pathlib import Path

report = {
    "schema_version": 1,
    "source": "sberkassa.site",
    "page": "/exchange",
    "read_only": True,
    "captured_at_utc": datetime.now(timezone.utc).isoformat(),
    "status": "SBERKASSA_EXCHANGE_CAPTURE_TIMEOUT",
    "phase": "currency_selection_or_rate_capture",
    "reason": "authenticated_but_exchange_inspection_not_completed_within_30_minute_browser_window",
    "details": {
        "manual_login_required": False,
        "session_authenticated": True,
        "quote_capture_started": True,
        "no_quote_saved": True,
    },
}
Path("sberkassa-exchange-diagnostic-report.json").write_text(
    json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
)
print("SBERKASSA_EXCHANGE_DIAGNOSTIC_REPORT_WRITTEN=sberkassa-exchange-diagnostic-report.json")
PY
fi
if [ ! -s sberkassa-exchange-diagnostic-report.json ] && { [ "$FINAL_SX_STATUS" = "SBERKASSA_EXCHANGE_WAITING_FOR_AUTH" ] || [ "$FINAL_SX_STATUS" = "SBERKASSA_EXCHANGE_SESSION_EXPIRED" ]; }; then
  python3 - <<'PY'
import json
from datetime import datetime, timezone
from pathlib import Path

report = {
    "schema_version": 1,
    "source": "sberkassa.site",
    "page": "/exchange",
    "read_only": True,
    "captured_at_utc": datetime.now(timezone.utc).isoformat(),
    "status": "AUTH_REQUIRED",
    "phase": "authentication",
    "reason": "manual_login_not_completed_within_30_minute_browser_window",
    "details": {
        "manual_login_required": True,
        "browser_kept_open_during_wait": True,
        "quote_capture_started": False,
        "no_quote_saved": True,
    },
}
Path("sberkassa-exchange-diagnostic-report.json").write_text(
    json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
)
print("SBERKASSA_EXCHANGE_DIAGNOSTIC_REPORT_WRITTEN=sberkassa-exchange-diagnostic-report.json")
PY
elif [ ! -s sberkassa-exchange-diagnostic-report.json ] && [ "$FINAL_SX_STATUS" = "SBERKASSA_EXCHANGE_SESSION_AUTHENTICATED" ]; then
  python3 - <<'PY'
import json
from datetime import datetime, timezone
from pathlib import Path

report = {
    "schema_version": 1,
    "source": "sberkassa.site",
    "page": "/exchange",
    "read_only": True,
    "captured_at_utc": datetime.now(timezone.utc).isoformat(),
    "status": "SBERKASSA_EXCHANGE_CAPTURE_TIMEOUT",
    "phase": "currency_selection_or_rate_capture",
    "reason": "authenticated_but_exchange_inspection_not_completed_within_30_minute_browser_window",
    "details": {
        "manual_login_required": False,
        "session_authenticated": True,
        "quote_capture_started": True,
        "no_quote_saved": True,
    },
}
Path("sberkassa-exchange-diagnostic-report.json").write_text(
    json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
)
print("SBERKASSA_EXCHANGE_DIAGNOSTIC_REPORT_WRITTEN=sberkassa-exchange-diagnostic-report.json")
PY
fi
echo "EID_SESSION_TIMEOUT"
tail -n 80 /tmp/eid-browser.log || true
exit 1
