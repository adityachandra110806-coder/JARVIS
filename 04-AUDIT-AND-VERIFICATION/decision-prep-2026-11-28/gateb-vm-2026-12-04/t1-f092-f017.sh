# Gate B VM (interim evidence): F-092 drain tests x5 (A1-A10 live in this file) + F-017 skip list (-rs)
cd /srv/jarvis/app
RUN() { sudo -u jarvis env PYTHONDONTWRITEBYTECODE=1 /srv/jarvis/venv/bin/python -m pytest -o cache_dir=/srv/jarvis/data/pytest-cache "$@"; }
for i in 1 2 3 4 5; do
  echo "== F-092 run $i =="
  RUN -q tests/test_f092_unauth_drain.py 2>&1 | tail -2
  echo "f092-run$i-exit=${PIPESTATUS[0]}"
done
echo "== F-092 test ids (A1-A10 coverage) =="
RUN -q --collect-only tests/test_f092_unauth_drain.py 2>&1 | tail -3
echo "== F-017: full hermetic suite with skip reasons (-rs) =="
RUN -q -rs 2>&1 | sudo -u jarvis tee /srv/jarvis/data/f017_rs_skips.txt | grep -E '^SKIPPED|^FAILED|passed|failed'
echo "f017-suite-exit=${PIPESTATUS[0]}"
echo "== F-017: symlink / os_enforced / W_OK related skips =="
sudo grep -iE '^SKIPPED.*(symlink|hardlink|os_enforced|W_OK|permission|root|windows|linux)' /srv/jarvis/data/f017_rs_skips.txt || echo "NONE of the F-017-related keywords appear in skip reasons"
echo "T1-DONE"
