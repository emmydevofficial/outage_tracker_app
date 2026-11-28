#!/usr/bin/env bash
# Run this on the VPS BEFORE replacing the unit files, to confirm what's
# really holding each port -- the real systemd-managed process, or a
# stray one started by hand (e.g. "streamlit run app.py" with no
# --server.port, which defaults to 8501) that systemctl doesn't know about.
export SYSTEMD_PAGER=  # belt-and-suspenders on top of --no-pager below

echo "=== what's bound to 8501/8502/8503 right now ==="
sudo ss -tulpn | grep -E ':(8501|8502|8503)\b' || echo "(nothing bound on any of the three ports)"

echo
echo "=== all streamlit processes, with full command line ==="
ps aux | grep -i "streamlit run" | grep -v grep

echo
echo "=== systemd's view of each service ==="
for svc in streamlit tcn-outage-manager incident-outage-request; do
  echo "--- $svc ---"
  systemctl is-active "$svc" 2>&1
  systemctl show "$svc" --no-pager -p MainPID -p ExecStart 2>&1
done

echo
echo "=== on-disk unit file vs. what systemd actually has loaded (catches a missed daemon-reload) ==="
for svc in streamlit tcn-outage-manager incident-outage-request; do
  echo "--- $svc: diff (empty output = in sync) ---"
  diff <(cat "/etc/systemd/system/$svc.service") <(systemctl cat "$svc" --no-pager 2>/dev/null | tail -n +2) || true
done

echo
echo "=== recent restart-loop history (look for 'start request repeated too quickly' = burst limit was hit) ==="
for svc in streamlit tcn-outage-manager incident-outage-request; do
  echo "--- $svc ---"
  journalctl -u "$svc" -n 20 --no-pager 2>&1
done
