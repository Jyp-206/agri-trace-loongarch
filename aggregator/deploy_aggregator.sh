#!/usr/bin/env bash
set -eu

# 部署 P17 云端汇聚服务(形态甲)到 VPS。
# 结构照搬 10_vps_provisioning/deploy_provision.sh, 但:
#   * 建低权限用户 p17agg + 独立数据目录 /var/lib/p17-aggregator;
#   * 随服务一同 ship 07 的 laptop_traceability 包(渲染兜底页, 与板端逐像素一致);
#   * 装 systemd + EnvironmentFile(强制强 admin 口令)。
# 真实 VPS_IP / 域名 / 口令通过环境变量或 /etc/p17-aggregator/aggregator.env 注入,
# 不写死在脚本里(遵守脱敏铁律)。
VPS="${VPS:-root@YOUR_VPS_IP}"
SRC="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
# 07 包路径(默认仓库布局的兄弟目录)。
LT_PKG="${LT_PKG:-$SRC/../07_laptop_traceability_service/laptop_traceability}"

echo "=== 部署云端汇聚服务到 VPS ==="

# 1. 低权限用户 + 目录
ssh "$VPS" "id -u p17agg >/dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin p17agg; \
  mkdir -p /opt/p17-aggregator /var/lib/p17-aggregator/devices /etc/p17-aggregator; \
  chown -R p17agg:p17agg /var/lib/p17-aggregator; \
  chmod 750 /var/lib/p17-aggregator"

# 2. 同步服务代码
scp "$SRC/aggregator_server.py" "$VPS:/opt/p17-aggregator/"
# 云端拉取式镜像 agent(经板端反向隧道只读拉整库 → 本机 /sync)。
scp "$SRC/cloud_pull_agent.py" "$VPS:/opt/p17-aggregator/"

# 3. 随服务 ship 07 的 laptop_traceability 包(复用 render_view / TraceabilityStore)
ssh "$VPS" "rm -rf /opt/p17-aggregator/laptop_traceability"
scp -r "$LT_PKG" "$VPS:/opt/p17-aggregator/laptop_traceability"

# 4. systemd 服务 + 环境文件
scp "$SRC/p17-aggregator.service" "$VPS:/etc/systemd/system/"
# 环境文件含口令: 若目标不存在才放示例, 避免覆盖已填好的真实值。
ssh "$VPS" "test -f /etc/p17-aggregator/aggregator.env || echo '请填写 /etc/p17-aggregator/aggregator.env (参考 aggregator.env.example)'"
scp "$SRC/aggregator.env.example" "$VPS:/etc/p17-aggregator/aggregator.env.example"
ssh "$VPS" "chown root:p17agg /etc/p17-aggregator/aggregator.env 2>/dev/null || true; \
  chmod 640 /etc/p17-aggregator/aggregator.env 2>/dev/null || true"

# 5. 启用服务(需先填好 aggregator.env, 否则强口令守卫会拒绝启动)
ssh "$VPS" "systemctl daemon-reload && systemctl enable --now p17-aggregator.service && sleep 1 && systemctl is-active p17-aggregator.service"

# 6. 部署云端拉取式镜像(timer 每 5min 把板端整库拉进本机 /sync)
scp "$SRC/p17-cloud-pull.service" "$SRC/p17-cloud-pull.timer" "$VPS:/etc/systemd/system/"
# 拉取 env 含 token: 若目标不存在才放示例, 避免覆盖已填好的真实值。
ssh "$VPS" "test -f /etc/p17-aggregator/cloud-pull.env || echo '请填写 /etc/p17-aggregator/cloud-pull.env (参考 cloud-pull.env.example)'"
scp "$SRC/cloud-pull.env.example" "$VPS:/etc/p17-aggregator/cloud-pull.env.example"
ssh "$VPS" "chown root:p17agg /etc/p17-aggregator/cloud-pull.env 2>/dev/null || true; \
  chmod 640 /etc/p17-aggregator/cloud-pull.env 2>/dev/null || true"
# 启用 timer(单次拉取由 timer 触发, 不直接 enable .service)。需先填好 cloud-pull.env。
ssh "$VPS" "systemctl daemon-reload && systemctl enable --now p17-cloud-pull.timer && systemctl is-active p17-cloud-pull.timer"

echo ""
echo "=== 部署完成 ==="
echo "健康检查: ssh $VPS 'curl -s http://127.0.0.1:19091/health'"
echo "拉取状态: ssh $VPS 'systemctl list-timers p17-cloud-pull.timer; journalctl -u p17-cloud-pull.service -n 20 --no-pager'"
echo ""
echo "启用 nginx 故障转移(板端为主、云端 backup):"
echo "  在 provisioning 服务侧设 P17_AGGREGATOR_PORT=19091 后重新签发各设备 nginx 配置,"
echo "  使每设备 server 块生成 upstream{板端; 云端 backup} + proxy_next_upstream;"
echo "  然后 nginx -t && systemctl reload nginx。"
