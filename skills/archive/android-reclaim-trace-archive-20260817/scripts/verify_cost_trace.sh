#!/bin/bash
# 快速验证：新 trace 行（cost / cost_one / shrink_active）是否出现在设备 ftrace
set -u -o pipefail
SERIAL=21121FDF600C4G
PYDIR=/home/nzzhao/.agents/skills/android-thp-fallback-sampler/scripts
OUT=/tmp/opencode/cost_trace_verify
mkdir -p "$OUT"

CAPTURES='[{"name":"main","buffer_kb":4096,"events":["mm_vmscan_reclaim_pages","mm_vmscan_direct_reclaim_begin","mm_vmscan_direct_reclaim_end","shrink_inactive_list","get_scan_count","mm_vmscan_lru_shrink_active"]},{"name":"kswapd","buffer_kb":2048,"events":["mm_vmscan_kswapd_wake","mm_vmscan_kswapd_sleep","shrink_inactive_list"]}]'

python3 - "$SERIAL" "$OUT" "$CAPTURES" <<'EOF'
import json, sys, time
serial, out, captures = sys.argv[1], sys.argv[2], json.loads(sys.argv[3])
sys.path.insert(0, "/home/nzzhao/.agents/skills/android-thp-fallback-sampler/scripts")
from utils.trace_utils import deploy_trace_probe, start_trace_probe, stop_trace_probe
from pathlib import Path
deploy_trace_probe(serial, captures, use_su=True)
start_trace_probe(serial, captures, use_su=True)
print("probe started")
open("/tmp/opencode/cost_verify_ready", "w").write("ok")
EOF

sleep 2
# 制造内存压力：批量启动 app
adb -s "$SERIAL" shell 'su -c "am start -W -n com.tencent.mm/.ui.LauncherUI" ' 2>/dev/null >/dev/null
adb -s "$SERIAL" shell 'su -c "am start -W -n com.tencent.mobileqq/.activity.SplashActivity" ' 2>/dev/null >/dev/null
adb -s "$SERIAL" shell 'su -c "am start -W -n com.sankuai.meituan/.MainActivity" ' 2>/dev/null >/dev/null
echo "stress started, waiting 60s..."
sleep 60

python3 - "$SERIAL" "$OUT" <<'EOF'
import json, sys
serial, out = sys.argv[1], sys.argv[2]
sys.path.insert(0, "/home/nzzhao/.agents/skills/android-thp-fallback-sampler/scripts")
from utils.trace_utils import stop_trace_probe
from pathlib import Path
captures = [{"name":"main"},{"name":"kswapd"}]
stop_trace_probe(serial, captures, Path(out), use_su=True)
print("probe stopped, traces at", out)
EOF

echo "=== new trace lines in main ==="
grep -c "cost_one" "$OUT/trace_main.txt" 2>/dev/null || echo "no trace_main"
grep -m3 "cost_one" "$OUT/trace_main.txt" 2>/dev/null
echo "=== cost events ==="
grep -m5 "cost anon\|cost file" "$OUT/trace_main.txt" 2>/dev/null
echo "=== shrink_active ==="
grep -m5 "shrink_active" "$OUT/trace_main.txt" 2>/dev/null
echo "=== kswapd ==="
grep -m3 "cost_one" "$OUT/trace_kswapd.txt" 2>/dev/null
