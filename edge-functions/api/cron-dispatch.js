/**
 * EdgeOne Makers 定时任务入口：触发 GitHub Actions「daily-update」workflow
 *
 * 路由：/api/cron-dispatch（由仓库根 edgeone.json 的 schedules 在
 *       周一至周五 16:00 Asia/Shanghai 自动 POST 调用）
 *
 * 鉴权：GitHub Fine-grained PAT 存放在 EdgeOne Makers 项目「生产环境」环境变量
 *       GITHUB_PAT 中（仅 Actions: Read and write + 只勾本仓库）。
 *       严禁把 token 写进仓库文件。
 *
 * 手动测试（部署且配好环境变量后）：
 *       curl -sS https://<站点域名>/api/cron-dispatch
 *       成功返回 {"ok":true,"upstream_status":204,...}
 */

const REPO = "tangxi666/a-share-cycle-panels";
const WORKFLOW = "daily.yml";
const REF = "main";

const json = (obj, status = 200) =>
  new Response(JSON.stringify(obj), {
    status,
    headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" },
  });

export default async function onRequest(context) {
  const at = new Date().toISOString();
  const method = (context.request && context.request.method) || "GET";
  if (method !== "POST" && method !== "GET") {
    return json({ ok: false, error: "method not allowed", at }, 405);
  }

  const token = (context.env && context.env.GITHUB_PAT) || "";
  if (!token) {
    return json({ ok: false, error: "missing env GITHUB_PAT (在 EdgeOne 控制台 项目设置 → 环境管理 → 生产 中添加并重新部署)", at }, 500);
  }

  const url = "https://api.github.com/repos/" + REPO + "/actions/workflows/" + WORKFLOW + "/dispatches";
  try {
    const r = await fetch(url, {
      method: "POST",
      headers: {
        "Authorization": "Bearer " + token,
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "Content-Type": "application/json",
        "User-Agent": "edgeone-makers-cron",
      },
      body: JSON.stringify({ ref: REF }),
    });
    const text = await r.text().catch(() => "");
    return json({
      ok: r.status === 204,
      upstream_status: r.status,
      upstream_body: text.slice(0, 300),
      at,
    });
  } catch (e) {
    const msg = e && e.message ? e.message : String(e);
    return json({ ok: false, error: "fetch failed: " + msg, at }, 502);
  }
}
