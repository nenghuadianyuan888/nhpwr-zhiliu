#!/bin/bash
# 定时波次：telegraph/graph 每 token 约 100 页/30 分钟，按 ~35 分钟间隔触发 3 轮
REPO=nenghuadianyuan888/nhpwr-zhiliu
cd "$(dirname "$0")/.." || exit 1
export GIT_SSH_COMMAND="ssh -i $HOME/.ssh/id_ed25519_nhpwr -o StrictHostKeyChecking=no"
LOG=_backlinks/logs/wave_loop.log
for k in 1 2 3; do
  echo "=== wave $k start $(date '+%F %T')" >> "$LOG"
  prev=$(gh run list --repo $REPO --workflow api-backlinks.yml --limit 1 --json databaseId --jq '.[0].databaseId')
  gh workflow run api-backlinks.yml --repo $REPO -f sites=zhiliu,suidao,gaosu,cctv,tongxin -f platforms=telegraph,graph,glanote -f per_platform=20 -f workers=1 >> "$LOG" 2>&1
  rid=""
  for i in $(seq 1 20); do
    sleep 6
    cur=$(gh run list --repo $REPO --workflow api-backlinks.yml --limit 1 --json databaseId --jq '.[0].databaseId')
    if [ -n "$cur" ] && [ "$cur" != "$prev" ]; then rid=$cur; break; fi
  done
  echo "wave $k run=$rid" >> "$LOG"
  if [ -n "$rid" ]; then
    gh run watch "$rid" --repo $REPO --exit-status --interval 20 > /dev/null 2>&1
    echo "wave $k finished $(date '+%F %T') exit=$?" >> "$LOG"
    gh run view "$rid" --repo $REPO --log 2>&1 | grep -E "\[api " | grep -E "PLATFORM-DONE|DONE|FAIL|BLOCK" | sed 's/^[^\[]*//' | tail -6 >> "$LOG"
  fi
  git fetch -q origin main && git reset -q --hard origin/main
  python3 -c "import json;d=json.load(open('_backlinks/logs/api_publish_state.json'));print('after wave $k total',len(d['published']),d['counts'])" >> "$LOG"
  if [ "$k" -lt 3 ]; then sleep 2100; fi
done
echo "=== ALL WAVES DONE $(date '+%F %T')" >> "$LOG"
