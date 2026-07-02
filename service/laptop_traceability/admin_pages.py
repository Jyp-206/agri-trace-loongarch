"""Admin warehouse management pages (multi-page architecture).

Each page is rendered through ``admin_page()`` which provides the shared
top navigation bar, base styles and common JS helpers. Pages only load the
API data they need, keeping each view focused and lightweight.
"""

from __future__ import annotations

ADMIN_BASE_CSS = """
*{box-sizing:border-box;margin:0;padding:0}
body{font-family:system-ui,sans-serif;background:#f5f5f5;color:#19352b}
.admin-layout{display:flex;min-height:100vh}
.admin-sidebar{width:220px;flex-shrink:0;background:#1c4733;color:#fff;display:flex;flex-direction:column;padding:18px 0;position:sticky;top:0;height:100vh;overflow-y:auto}
.admin-sidebar .nav-brand{font-weight:700;font-size:1.2em;color:#fff;text-decoration:none;padding:0 20px 16px;border-bottom:1px solid rgba(255,255,255,.12);margin-bottom:10px}
.admin-sidebar .nav-group-box{border-top:1px solid rgba(255,255,255,.08);margin-top:6px}
.admin-sidebar .nav-group-box:first-of-type{border-top:none;margin-top:0}
.admin-sidebar .nav-group{display:flex;align-items:center;gap:8px;color:#cfeede;font-weight:600;font-size:.82em;letter-spacing:.08em;padding:16px 20px 12px;text-transform:none;cursor:pointer;list-style:none;user-select:none}
.admin-sidebar .nav-group::-webkit-details-marker{display:none}
.admin-sidebar .nav-group::before{content:"";width:4px;height:4px;border-radius:50%;background:#7fd1a3;flex-shrink:0}
.admin-sidebar .nav-group:hover{color:#fff}
.admin-sidebar .nav-group-label{flex:1}
.admin-sidebar .nav-caret{font-size:.9em;color:#8fc5a8;transition:transform .18s}
.admin-sidebar .nav-group-box[open] .nav-caret{transform:rotate(180deg)}
.admin-sidebar .nav-link{display:block;color:#d8eee2;text-decoration:none;padding:9px 20px 9px 30px;font-size:.92em;border-left:3px solid transparent}
.admin-sidebar .nav-link:hover{background:rgba(255,255,255,.1);color:#fff}
.admin-sidebar .nav-active{background:rgba(255,255,255,.16);color:#fff;font-weight:600;border-left-color:#fff}
.admin-sidebar .nav-spacer{flex:1}
.admin-sidebar .nav-logout{margin:10px 20px 0;border:1px solid rgba(255,255,255,.5);background:transparent;color:#fff;padding:8px 14px;border-radius:6px;cursor:pointer;font-size:.9em}
.admin-sidebar .nav-logout:hover{background:rgba(255,255,255,.15)}
.admin-content{flex:1;min-width:0;overflow-x:auto;padding:24px 20px}
.admin-main{max-width:1000px;margin:0 auto}
.admin-main-wide{max-width:1500px;margin:0 auto}
.admin-main h1{margin-bottom:16px}
.dashboard{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:14px;margin-bottom:20px}
.dash-card{position:relative;text-align:left;padding:18px 18px 16px;border-radius:12px;box-shadow:0 2px 8px rgba(20,48,36,.08);min-width:0;overflow:hidden;transition:transform .12s,box-shadow .12s}
.dash-card::before{content:"";position:absolute;left:0;top:0;bottom:0;width:4px;background:currentColor;opacity:.55}
.dash-card:hover{transform:translateY(-2px);box-shadow:0 8px 20px rgba(20,48,36,.14)}
.dash-number{font-size:2.3em;font-weight:800;line-height:1.05;letter-spacing:-.02em}
.dash-label{font-size:.88em;margin-top:8px;color:#5a6b62;font-weight:500}
.dash-card-blue{background:#eaf4fe;color:#1565c0}
.dash-card-green{background:#e7f6ea;color:#2e7d32}
.dash-card-orange{background:#fff3e0;color:#e65100}
.dash-card-gray{background:#eef1f0;color:#5a6b62}
.dash-card-purple{background:#f5ecfa;color:#6a1b9a}
.dash-grid{display:grid;grid-template-columns:1.4fr 1fr;gap:16px;align-items:start}
.dash-panel{background:#fff;border:1px solid #e6efe9;border-radius:12px;padding:18px 20px;box-shadow:0 2px 8px rgba(20,48,36,.06)}
.dash-panel h2{font-size:1.02em;color:#1c4733;margin-bottom:14px;display:flex;align-items:center;gap:8px}
.dash-panel h2 .panel-icon{font-size:1.15em}
.dash-panel .panel-empty{color:#9aa8a0;font-size:.9em;padding:10px 0}
.dash-stack{display:flex;flex-direction:column;gap:16px}
.kind-bar{margin-bottom:12px}
.kind-bar:last-child{margin-bottom:0}
.kind-bar .kind-row{display:flex;justify-content:space-between;font-size:.9em;margin-bottom:5px;color:#40544b}
.kind-bar .kind-name{font-weight:600}
.kind-bar .kind-count{color:#60726a}
.kind-bar .kind-track{height:9px;background:#eef3f0;border-radius:6px;overflow:hidden}
.kind-bar .kind-fill{height:100%;border-radius:6px;background:linear-gradient(90deg,#2e7d32,#7fd1a3);min-width:3px;transition:width .4s}
.mini-log{list-style:none}
.mini-log li{padding:9px 0;border-top:1px solid #f0f4f2;font-size:.88em;display:flex;gap:8px;align-items:baseline}
.mini-log li:first-child{border-top:none}
.mini-log .ml-time{color:#9aa8a0;font-size:.82em;white-space:nowrap;flex-shrink:0}
.mini-log .ml-action{font-weight:600;color:#246b4b;white-space:nowrap;flex-shrink:0}
.mini-log .ml-name{color:#40544b;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.expiry-list{list-style:none}
.expiry-list li{display:flex;justify-content:space-between;align-items:center;gap:8px;padding:9px 10px;border-radius:8px;margin-bottom:6px;font-size:.88em;cursor:pointer;transition:background .12s}
.expiry-list li:hover{background:#f6faf8}
.expiry-list .ex-info{overflow:hidden}
.expiry-list .ex-id{font-weight:600;color:#40544b;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.expiry-list .ex-meta{color:#8a988f;font-size:.85em;margin-top:2px}
.mini-rec{list-style:none}
.mini-rec li{display:flex;align-items:center;gap:10px;padding:9px 0;border-top:1px solid #f0f4f2;font-size:.88em}
.mini-rec li:first-child{border-top:none}
.mini-rec .mr-name{flex:1;color:#40544b;font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.mini-rec .mr-time{color:#9aa8a0;font-size:.82em;white-space:nowrap}
@media(max-width:900px){.dash-grid{grid-template-columns:1fr}}
.index-cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:16px}
.index-card{display:block;background:#fff;border:1px solid #e2ebe6;border-radius:12px;padding:24px;text-decoration:none;color:#19352b;box-shadow:0 1px 3px rgba(0,0,0,.08);transition:transform .12s,box-shadow .12s}
.index-card:hover{transform:translateY(-3px);box-shadow:0 6px 18px rgba(20,48,36,.14)}
.index-card .card-icon{font-size:2.4em;line-height:1}
.index-card .card-title{font-size:1.25em;font-weight:700;margin-top:12px}
.index-card .card-desc{color:#60726a;font-size:.92em;margin-top:8px;line-height:1.5}
.filters{background:#fff;padding:16px;border-radius:8px;margin-bottom:16px;box-shadow:0 1px 3px rgba(0,0,0,.1)}
.filters h2{font-size:1.05em;margin-bottom:12px}
.filter-grid{display:grid;grid-template-columns:2fr repeat(2,minmax(96px,1fr)) auto;gap:8px;align-items:end}
.filter-grid label{display:flex;flex-direction:column;font-size:.9em;color:#555}
.filter-grid input,.filter-grid select{padding:7px;border:1px solid #ddd;border-radius:4px;margin-top:2px;background:#fff}
.filter-grid button{padding:7px 12px;border:none;border-radius:4px;background:#757575;color:#fff;cursor:pointer;white-space:nowrap}
.filter-summary{color:#666;font-size:.9em;margin-top:10px}
.batch-filters{background:#fff;padding:16px;border-radius:8px;margin-bottom:12px;box-shadow:0 1px 3px rgba(0,0,0,.1)}
.batch-filters h3{font-size:1em;margin-bottom:10px}
.batch-filter-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:8px;align-items:end}
.batch-filter-grid label{display:flex;flex-direction:column;font-size:.9em;color:#555}
.batch-filter-grid input,.batch-filter-grid select{padding:7px;border:1px solid #ddd;border-radius:4px;margin-top:2px;background:#fff}
.batch-filter-actions{display:flex;align-items:flex-end}
.batch-filter-grid button{width:100%;padding:7px 12px;border:none;border-radius:4px;background:#757575;color:#fff;cursor:pointer;white-space:nowrap}
.product-list{list-style:none}
.product-item{background:#fff;padding:16px;margin-bottom:8px;border-radius:8px;box-shadow:0 1px 3px rgba(0,0,0,.1);display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px}
.product-item .info{flex:1;min-width:200px}
.product-item .name{font-weight:bold;font-size:1.1em}
.product-item .meta{color:#666;font-size:.9em;margin-top:4px}
.product-item .actions button{margin-left:8px;padding:6px 12px;border:none;border-radius:4px;cursor:pointer}
.btn-del{background:#d32f2f;color:#fff}
.btn-edit{background:#ff9800;color:#fff}
.btn-active{background:#4caf50;color:#fff}
.btn-status{background:#1976d2;color:#fff}
.btn-archive{background:#757575;color:#fff}
.badge{display:inline-block;background:#e3f2fd;color:#1565c0;padding:2px 8px;border-radius:10px;font-size:.8em;margin-left:8px}
.season-on{background:#e8f5e9;color:#2e7d32}
.season-off{background:#eeeeee;color:#616161}
.status-badge{display:inline-block;padding:2px 8px;border-radius:10px;font-size:.8em;margin-left:8px}
.status-active{background:#e8f5e9;color:#2e7d32}
.status-pending{background:#fff3e0;color:#e65100}
.status-disabled{background:#eeeeee;color:#616161}
.status-archived{background:#eeeeee;color:#616161}
.form-section{background:#fff;padding:16px;border-radius:8px;margin-top:16px;box-shadow:0 1px 3px rgba(0,0,0,.1)}
.form-section h2{margin-bottom:12px}
.form-grid{display:grid;grid-template-columns:1fr 1fr;gap:8px}
.form-grid label{display:flex;flex-direction:column;font-size:.9em;color:#555}
.form-grid .field{display:flex;flex-direction:column;font-size:.9em;color:#555}
.form-grid .field>.field-label{margin-bottom:2px}
.form-grid input,.form-grid textarea{padding:6px;border:1px solid #ddd;border-radius:4px;margin-top:2px}
.form-grid textarea{grid-column:1/-1;min-height:60px}
.form-actions{margin-top:12px}
.form-actions button{padding:8px 20px;background:#1976d2;color:#fff;border:none;border-radius:4px;cursor:pointer}
.input-with-btn{display:flex;gap:6px;margin-top:2px}
.input-with-btn input{flex:1}
.input-with-btn .mini-btn{padding:0 10px;border:1px solid #cbd8d1;border-radius:4px;background:#f0f5f2;color:#40544b;cursor:pointer;white-space:nowrap;font-size:.85em}
.input-with-btn .mini-btn:hover{background:#e0ebe4}
.chip-row{display:flex;gap:6px;flex-wrap:wrap;margin-top:4px}
.chip{padding:4px 10px;border:1px solid #cbd8d1;border-radius:14px;background:#fff;color:#40544b;cursor:pointer;font-size:.82em}
.chip:hover{background:#f0f5f2;border-color:#9ec3ad}
.qty-stepper{display:flex;align-items:center;gap:4px;margin-top:2px}
.qty-stepper button{width:30px;height:30px;border:1px solid #cbd8d1;border-radius:4px;background:#f0f5f2;color:#246b4b;font-size:1.1em;cursor:pointer;line-height:1}
.qty-stepper button:hover{background:#e0ebe4}
.qty-stepper input{width:72px;text-align:center}
.input-warn{border-color:#d32f2f!important;background:#fff5f5}
.field-hint{font-size:.78em;margin-top:3px;min-height:14px}
.field-hint.err{color:#c62828}
.field-hint.ok{color:#2e7d32}
.storage-details{margin-top:10px;border:1px solid #e2ebe6;border-radius:6px;padding:10px 12px;background:#fafdfb}
.storage-details summary{cursor:pointer;color:#40544b;font-weight:600;font-size:.92em}
#status{margin-top:8px;padding:8px;border-radius:4px;display:none}
.status-ok{background:#e8f5e9;color:#2e7d32;display:block!important}
.status-err{background:#ffebee;color:#c62828;display:block!important}
.operation-log{list-style:none;background:#fff;padding:16px;border-radius:8px;box-shadow:0 1px 3px rgba(0,0,0,.1)}
.operation-log li{padding:8px 0;border-top:1px solid #eee;color:#555;font-size:.9em}
.operation-log li:first-child{border-top:none}
.operation-log .log-time{color:#777;margin-right:8px}
.operation-log .log-action{font-weight:bold;color:#333;margin-right:8px}
.batch-list{list-style:none;margin:12px 0}
.batch-item{background:#fff;border:1px solid #eee;border-radius:8px;padding:12px;margin-bottom:8px;display:flex;justify-content:space-between;gap:12px;align-items:center;flex-wrap:wrap;box-shadow:0 1px 3px rgba(0,0,0,.06)}
.batch-item .info{flex:1;min-width:200px}
.batch-item .name{font-weight:bold}
.batch-item .meta{color:#666;font-size:.9em;margin-top:4px}
.batch-item .actions button{margin-left:8px;padding:6px 12px;border:none;border-radius:4px;cursor:pointer}
.bulk-action-bar{display:none;position:sticky;top:0;z-index:20;align-items:center;gap:8px;flex-wrap:wrap;background:#fff;border:1px solid #cfe0d6;border-left:4px solid #246b4b;border-radius:8px;padding:10px 12px;margin:0 0 12px;box-shadow:0 2px 10px rgba(20,48,36,.12)}
.bulk-action-bar.is-visible{display:flex}
.bulk-count{font-weight:600;color:#246b4b;white-space:nowrap}
.bulk-spacer{flex:1}
.bulk-new-data{display:none;color:#e65100;font-size:.85em}
.bulk-new-data.visible{display:inline}
.bulk-action-bar .btn-secondary{background:#f0f5f2;color:#246b4b;border:1px solid #9ec3ad;padding:5px 10px;border-radius:4px;cursor:pointer;font-size:.88em;white-space:nowrap}
.item-select{display:flex;align-items:center;padding-right:10px;flex-shrink:0}
.bulk-checkbox{width:18px;height:18px;cursor:pointer;accent-color:#246b4b}
.product-item.is-selected,.batch-item.is-selected{border-left:3px solid #246b4b;background:#f8fbf9}
.batch-pagination{display:flex;align-items:center;gap:12px;margin:12px 0}
.batch-pagination button{padding:6px 14px;border:1px solid #cbd8d1;border-radius:6px;background:#fff;cursor:pointer}
.batch-pagination button:disabled{opacity:.4;cursor:not-allowed}
.batch-expiring{background:#fff3e0;color:#e65100}
.batch-expired{background:#ffebee;color:#c62828}
.batch-ok{background:#e8f5e9;color:#2e7d32}
.record-table{width:100%;border-collapse:collapse;background:#fff;border-radius:8px;overflow:hidden;box-shadow:0 1px 3px rgba(0,0,0,.1);font-size:.9em;table-layout:auto}
.record-table th,.record-table td{padding:10px 12px;text-align:left;border-bottom:1px solid #eee;vertical-align:middle}
.record-table th{background:#f0f5f2;color:#40544b;font-weight:600;white-space:nowrap}
.record-table tbody tr:hover{background:#f8fbf9}
.record-table td:nth-child(4),.record-table td:nth-child(5),.record-table td:nth-child(6),.record-table td:nth-child(7),.record-table td:nth-child(8),.record-table td:nth-child(9){white-space:nowrap}
.record-table td:nth-child(3){min-width:120px}
.record-table .status-badge{white-space:nowrap;margin-left:0}
.record-table .qr-thumb{width:40px;height:40px;object-fit:contain;background:#fff;border:1px solid #eee;border-radius:4px}
.record-table .rid{font-family:monospace;font-size:.92em;color:#555}
.record-table .btn-view{padding:5px 12px;border:none;border-radius:4px;background:#1976d2;color:#fff;cursor:pointer;white-space:nowrap}
.record-empty{padding:24px;text-align:center;color:#888}
.record-modal{position:fixed;inset:0;z-index:50;display:none;background:rgba(0,0,0,.45);overflow-y:auto;padding:24px}
.record-modal.open{display:block}
.record-modal .modal-card{max-width:760px;margin:0 auto;background:#fff;border-radius:10px;padding:22px;box-shadow:0 12px 36px rgba(0,0,0,.25)}
.record-modal .modal-head{display:flex;justify-content:space-between;align-items:center;margin-bottom:14px}
.record-modal .modal-close{border:none;background:#eee;color:#333;width:32px;height:32px;border-radius:16px;cursor:pointer;font-size:1.1em}
.record-modal .modal-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;margin-bottom:14px}
.record-modal .modal-item{border-top:1px solid #eee;padding-top:6px}
.record-modal .modal-item span{display:block;color:#888;font-size:.8em}
.record-modal .modal-item strong{display:block;margin-top:2px;font-size:.95em;word-break:break-word}
.record-modal .modal-section{margin-top:14px}
.record-modal .modal-section h3{font-size:.95em;color:#40544b;margin-bottom:8px}
.record-modal .modal-photos{display:grid;grid-template-columns:repeat(auto-fit,minmax(120px,1fr));gap:8px}
.record-modal .modal-photos img{width:100%;aspect-ratio:4/3;object-fit:contain;background:#f3f3f3;border:1px solid #eee;border-radius:4px}
.record-modal .modal-qr{width:120px;height:120px;background:#fff;border:1px solid #eee;border-radius:6px;padding:6px}
.record-modal .event-list{list-style:none;font-size:.85em}
.record-modal .event-list li{padding:6px 0;border-top:1px solid #f0f0f0;color:#555}
.record-modal .event-list .ev-src{font-weight:600;color:#246b4b;margin-right:8px}
.record-modal .modal-link{display:inline-block;margin-top:6px;color:#1565c0;text-decoration:none}
@media(max-width:760px){
.admin-layout{flex-direction:column}
.admin-sidebar{width:100%;height:auto;position:static;flex-direction:row;flex-wrap:wrap;align-items:center;padding:10px;overflow-x:auto}
.admin-sidebar .nav-brand{border-bottom:none;padding:0 12px 0 6px;margin-bottom:0}
.admin-sidebar .nav-group-box{border-top:none;margin-top:0;display:flex}
.admin-sidebar .nav-group{display:none}
.admin-sidebar .nav-group-items{display:flex;flex-wrap:wrap;gap:4px}
.admin-sidebar .nav-link{padding:6px 12px;border-left:none;border-radius:6px}
.admin-sidebar .nav-active{border-left:none}
.admin-sidebar .nav-spacer{flex:0}
.admin-sidebar .nav-logout{margin:0 0 0 auto}
.filter-grid,.batch-filter-grid{grid-template-columns:1fr 1fr}
.filter-grid label:first-child{grid-column:1/-1}
.record-modal .modal-grid{grid-template-columns:1fr}
.bulk-spacer{display:none}
.bulk-action-bar button{flex:1 1 auto}
}
"""

ADMIN_SHARED_JS = """
var adminTabKey="warehouse_admin_tab";
var adminTabReady=sessionStorage.getItem(adminTabKey)==="1";
var adminSessionEnding=false;
function endAdminSession(){if(adminSessionEnding)return;adminSessionEnding=true;fetch("/admin/products/logout",{method:"POST",keepalive:true}).catch(function(){}).finally(function(){window.location="/admin/products/login";});}
if(!adminTabReady){endAdminSession();}
function headers(){return{"Content-Type":"application/json"};}
function apiError(message,meta){var e=new Error(message);e.userMessage=message;if(meta)Object.keys(meta).forEach(function(k){e[k]=meta[k];});return e;}
function apiErrorMessage(e){var msg=e&&e.userMessage?e.userMessage:String(e&&e.message?e.message:e);if(e&&e.url)msg+="（请求："+e.url+(e.status?("，状态："+e.status):"")+"）";return msg;}
function isTransientApiError(e){return !e||e.status===0||e.status===502||e.status===503||e.status===504||e.nonJson;}
function fetchJson(url,options){return fetchJsonWithRetry(url,options,0);}
function fetchJsonWithRetry(url,options,attempt){return fetch(url,options).then(function(response){var contentType=String(response.headers.get("Content-Type")||"").toLowerCase();var loginRedirect=response.redirected||String(response.url||"").indexOf("/admin/products/login")>=0;if(response.status===401||loginRedirect){endAdminSession();throw apiError("登录状态已失效，请重新登录",{url:url,status:response.status});}if(contentType.indexOf("application/json")<0){return response.text().then(function(){throw apiError("服务返回了非 JSON 响应，请刷新页面或稍后重试",{url:url,status:response.status,nonJson:true});});}return response.json().catch(function(){throw apiError("服务返回了无效 JSON 数据，请稍后重试",{url:url,status:response.status});}).then(function(data){if(!response.ok)throw apiError(data&&data.error?data.error:("请求失败："+response.status),{url:url,status:response.status});return data;});}).catch(function(e){if(attempt>=2||!isTransientApiError(e))throw e;return new Promise(function(resolve){setTimeout(resolve,350*(attempt+1));}).then(function(){return fetchJsonWithRetry(url,options,attempt+1);});});}
function esc(s){return String(s||"").replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;");}
function showStatus(msg,ok){var el=document.getElementById("status");if(!el)return;el.textContent=msg;el.className=ok?"status-ok":"status-err";}
// --- 侧边栏分组展开状态持久化：多页架构下翻页会重渲染侧边栏，用 sessionStorage 记住每个分组的展开/收起，避免点一个分组里的项导致另一个分组收起。
var NAV_GROUP_KEY="warehouse_nav_groups";
function readNavGroupState(){try{return JSON.parse(sessionStorage.getItem(NAV_GROUP_KEY)||"{}")||{};}catch(e){return {};}}
function writeNavGroupState(state){try{sessionStorage.setItem(NAV_GROUP_KEY,JSON.stringify(state));}catch(e){}}
function initNavGroupMemory(){var boxes=document.querySelectorAll(".admin-sidebar .nav-group-box");if(!boxes.length)return;var state=readNavGroupState();boxes.forEach(function(box){var id=box.getAttribute("data-group");if(!id)return;if(Object.prototype.hasOwnProperty.call(state,id)){box.open=!!state[id];}box.addEventListener("toggle",function(){var s=readNavGroupState();s[id]=box.open;writeNavGroupState(s);});});}
// --- 轮询管理器：页面隐藏时暂停轮询，翻页/切换时取消未完成的旧请求，降低单核板端的请求堆积。
function makePoller(fn,intervalMs){var timer=null;function tick(){if(document.hidden)return;fn();}return {start:function(){if(timer)return;timer=setInterval(tick,intervalMs);},stop:function(){if(timer){clearInterval(timer);timer=null;}}};}
"""

_NAV_TOP = ("dashboard", "/admin/products/dashboard", "📊 数据看板")
_NAV_GROUPS = [
    ("数据源管理", [
        ("products", "/admin/products/products", "🍎 产品管理"),
        ("batches", "/admin/products/batches", "📦 批次管理"),
        ("log", "/admin/products/log", "📋 操作日志"),
    ]),
    ("采集记录管理", [
        ("records", "/admin/products/records", "🔍 记录查询"),
    ]),
]


def _nav_link(active_tab: str, key: str, url: str, label: str) -> str:
    cls = "nav-link nav-active" if key == active_tab else "nav-link"
    return '<a href="%s" class="%s">%s</a>' % (url, cls, label)


def _sidebar_html(active_tab: str) -> str:
    parts = ['<nav class="admin-sidebar">']
    parts.append('<a href="/admin/products" class="nav-brand">追溯后台</a>')
    parts.append(_nav_link(active_tab, *_NAV_TOP))
    for group_label, items in _NAV_GROUPS:
        group_keys = [key for key, _url, _label in items]
        is_open = " open" if active_tab in group_keys else ""
        parts.append('<details class="nav-group-box" data-group="%s"%s>' % (group_label, is_open))
        parts.append('<summary class="nav-group"><span class="nav-group-label">%s</span><span class="nav-caret">▾</span></summary>' % group_label)
        parts.append('<div class="nav-group-items">')
        for key, url, label in items:
            parts.append(_nav_link(active_tab, key, url, label))
        parts.append("</div>")
        parts.append("</details>")
    parts.append('<div class="nav-spacer"></div>')
    parts.append('<button type="button" class="nav-logout" onclick="endAdminSession()">退出登录</button>')
    parts.append("</nav>")
    return "".join(parts)


def admin_page(title: str, active_tab: str, body_html: str, page_js: str = "", wide: bool = False) -> str:
    """Render a full admin page with shared sidebar, styles and JS helpers."""
    main_cls = "admin-main admin-main-wide" if wide else "admin-main"
    return (
        "<!DOCTYPE html>\n"
        '<html lang="zh-CN"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        "<title>%s</title><style>%s</style></head><body>"
        '<div class="admin-layout">'
        "%s"
        '<div class="admin-content"><main class="%s">%s</main></div>'
        "</div>"
        "<script>%s\ninitNavGroupMemory();\nif(adminTabReady){%s}</script>"
        "</body></html>"
    ) % (title, ADMIN_BASE_CSS, _sidebar_html(active_tab), main_cls, body_html, ADMIN_SHARED_JS, page_js)


_DASHBOARD_BODY = """
<h1>数据看板</h1>
<div class="dashboard" aria-label="仓库数据看板">
<div class="dash-card dash-card-blue"><div class="dash-number" id="dash-total">0</div><div class="dash-label">总产品数</div></div>
<div class="dash-card dash-card-green"><div class="dash-number" id="dash-active">0</div><div class="dash-label">启用产品</div></div>
<div class="dash-card dash-card-gray"><div class="dash-number" id="dash-archived">0</div><div class="dash-label">停用产品</div></div>
<div class="dash-card dash-card-purple"><div class="dash-number" id="dash-records">0</div><div class="dash-label">追溯记录</div></div>
<div class="dash-card batch-expiring"><div class="dash-number" id="dash-expiring">0</div><div class="dash-label">即将过期</div></div>
<div class="dash-card batch-expired"><div class="dash-number" id="dash-expired-batches">0</div><div class="dash-label">已过期批次</div></div>
</div>
<div class="dash-grid">
<div class="dash-panel">
<h2><span class="panel-icon">🍎</span>水果种类分布</h2>
<div id="dash-kind-dist"><div class="panel-empty">加载中…</div></div>
</div>
<div class="dash-stack">
<div class="dash-panel">
<h2><span class="panel-icon">⏰</span>批次到期提醒</h2>
<ul class="expiry-list" id="dash-expiry-list"><li class="panel-empty">加载中…</li></ul>
</div>
<div class="dash-panel">
<h2><span class="panel-icon">📋</span>近期操作动态</h2>
<ul class="mini-log" id="dash-recent-log"><li class="panel-empty">加载中…</li></ul>
</div>
<div class="dash-panel">
<h2><span class="panel-icon">🔍</span>近期采集记录</h2>
<ul class="mini-rec" id="dash-recent-rec"><li class="panel-empty">加载中…</li></ul>
</div>
</div>
</div>
"""

_DASHBOARD_JS = """
var dashProductNames={};
function updateDashboard(products,batches){var stats={total:products.length,active:0,archived:0,records:0,expiring:0,expiredBatches:0};products.forEach(function(p){var status=p.status||"active";if(status==="archived")stats.archived++;else stats.active++;stats.records+=parseInt(p.record_count)||0;});(batches||[]).forEach(function(b){if(b.is_expired)stats.expiredBatches++;else if(b.is_expiring_soon)stats.expiring++;});document.getElementById("dash-total").textContent=stats.total;document.getElementById("dash-active").textContent=stats.active;document.getElementById("dash-archived").textContent=stats.archived;document.getElementById("dash-records").textContent=stats.records;document.getElementById("dash-expiring").textContent=stats.expiring;document.getElementById("dash-expired-batches").textContent=stats.expiredBatches;}
function renderKindDist(products){var box=document.getElementById("dash-kind-dist");if(!box)return;var map={};products.forEach(function(p){if((p.status||"active")==="archived")return;var k=String(p.fruit_kind||"未分类").trim()||"未分类";map[k]=(map[k]||0)+(parseInt(p.record_count)||0);});var rows=Object.keys(map).map(function(k){return{name:k,count:map[k]};}).sort(function(a,b){return b.count-a.count;});if(!rows.length){box.innerHTML='<div class="panel-empty">暂无产品数据</div>';return;}var max=rows.reduce(function(m,r){return Math.max(m,r.count);},0)||1;box.innerHTML=rows.slice(0,8).map(function(r){var pct=Math.round(r.count/max*100);return '<div class="kind-bar"><div class="kind-row"><span class="kind-name">'+esc(r.name)+'</span><span class="kind-count">'+r.count+' 条</span></div><div class="kind-track"><div class="kind-fill" style="width:'+pct+'%"></div></div></div>';}).join("");}
function renderExpiryList(batches){var box=document.getElementById("dash-expiry-list");if(!box)return;var items=(batches||[]).filter(function(b){return b.is_expired||b.is_expiring_soon;}).sort(function(a,b){return (a.is_expired?0:1)-(b.is_expired?0:1);});if(!items.length){box.innerHTML='<li class="panel-empty">暂无即将到期或已过期批次</li>';return;}box.innerHTML=items.slice(0,6).map(function(b){var name=dashProductNames[b.product_tag_id]||b.product_tag_id||"";var tag=b.is_expired?'<span class="status-badge batch-expired">已过期</span>':'<span class="status-badge batch-expiring">即将过期</span>';return '<li onclick="location.href=\\'/admin/products/batches?product_tag_id='+encodeURIComponent(b.product_tag_id||"")+'\\'"><div class="ex-info"><div class="ex-id">'+esc(b.batch_id||"")+'</div><div class="ex-meta">'+esc(name)+' · 到期 '+esc(b.expiry_time||"未知")+'</div></div>'+tag+'</li>';}).join("");}
function renderRecentLog(log){var box=document.getElementById("dash-recent-log");if(!box)return;var labels={add:"新增",update:"更新",delete:"删除",status_change:"状态变更",season_change:"应季变更",batch_add:"新增批次",batch_update:"批次状态",batch_delete:"删除批次",batch_out:"批次出库"};var items=(log||[]).slice().reverse().slice(0,6);if(!items.length){box.innerHTML='<li class="panel-empty">暂无操作记录</li>';return;}box.innerHTML=items.map(function(it){var name=dashProductNames[it.product_tag_id]||"";var det=String(it.detail||"");if(!name&&det){var pos=det.indexOf("：");name=pos>=0?det.slice(pos+1):det;}return '<li><span class="ml-time">'+esc(it.time||"")+'</span><span class="ml-action">'+esc(labels[it.action]||it.action||"操作")+'</span><span class="ml-name">'+esc(name)+'</span></li>';}).join("");}
function renderRecentRec(records){var box=document.getElementById("dash-recent-rec");if(!box)return;if(!records.length){box.innerHTML='<li class="panel-empty">暂无采集记录</li>';return;}box.innerHTML=records.slice(0,6).map(function(r){var name=r.display_name||r.kind||r.product_tag_id||r.id||"";var t=r.package_time||r.complete_time||r.upload_time||"";return '<li><span class="mr-name">'+esc(name)+'</span><span class="mr-time">'+esc(t)+'</span></li>';}).join("");}
function loadDashboard(){Promise.all([fetchJson("/api/products"),fetchJson("/api/batches?page_size=0")]).then(function(results){var products=results[0].products||[];var batches=results[1].batches||[];dashProductNames={};products.forEach(function(p){dashProductNames[p.product_tag_id]=p.display_name;});updateDashboard(products,batches);renderKindDist(products);renderExpiryList(batches);}).catch(function(){});fetchJson("/api/products/log").then(function(d){renderRecentLog(d.operation_log||[]);}).catch(function(){});fetchJson("/api/admin/records?page=1&page_size=6").then(function(d){renderRecentRec(d.records||[]);}).catch(function(){});}
loadDashboard();
var dashPoller=makePoller(loadDashboard,30000);dashPoller.start();
document.addEventListener("visibilitychange",function(){if(!document.hidden)loadDashboard();});
"""


def dashboard_page() -> str:
    return admin_page("数据看板 - 产品仓库管理", "dashboard", _DASHBOARD_BODY, _DASHBOARD_JS)


_PRODUCTS_BODY = """
<h1>产品管理</h1>
<div class="filters" aria-label="产品筛选">
<h2>筛选产品</h2>
<div class="filter-grid">
<label>关键词<input type="search" id="filter-text" placeholder="名称、ID、种类、品种、产地"></label>
<label>水果种类<select id="filter-kind"><option value="">全部种类</option></select></label>
<label>状态<select id="filter-status"><option value="">全部状态</option><option value="active">启用</option><option value="archived">停用</option></select></label>
<button type="button" id="filter-reset" onclick="resetFilters()">重置筛选</button>
</div>
<div class="filter-summary" id="filter-summary"></div>
</div>
<div class="bulk-action-bar" id="product-bulk-bar" aria-live="polite">
<span class="bulk-count" id="product-sel-count">已选 0 项</span>
<button type="button" class="btn-secondary" onclick="selectAllProductsOnPage()">选择本页</button>
<button type="button" class="btn-secondary" onclick="deselectAllProducts()">取消选择</button>
<button type="button" class="btn-archive" onclick="bulkProductAction('archive')">批量停用</button>
<button type="button" class="btn-active" onclick="bulkProductAction('activate')">批量启用</button>
<button type="button" class="btn-active" onclick="bulkProductAction('make_seasonal')">标记应季</button>
<button type="button" class="btn-archive" onclick="bulkProductAction('make_non_seasonal')">标记过季</button>
<button type="button" class="btn-del" onclick="bulkProductAction('delete')">批量删除</button>
<span class="bulk-spacer"></span>
<span class="bulk-new-data" id="product-new-data">有新数据</span>
<button type="button" class="btn-secondary" id="product-refresh-now" style="display:none" onclick="refreshProductsNow()">刷新列表</button>
</div>
<ul class="product-list" id="list"></ul>
<div class="batch-pagination" id="product-pagination"></div>
<datalist id="dl-kind"></datalist>
<datalist id="dl-variety"></datalist>
<datalist id="dl-origin"></datalist>
<datalist id="dl-humidity">
<option value="避免高温闷放，保持通风"></option>
<option value="常温放置容易变软，建议冷藏并避免挤压"></option>
<option value="保持阴凉通风，避免阳光直射"></option>
<option value="避免与有异味物品同放"></option>
</datalist>
<div class="form-section"><h2 id="form-title">添加新产品</h2>
<div class="form-grid">
<label>产品ID<input id="f-id" placeholder="留空自动生成"><div class="field-hint" id="f-id-hint"></div></label>
<label>显示名称<input id="f-name" placeholder="如 烟台红富士苹果"></label>
<label>水果种类<input id="f-kind" list="dl-kind" placeholder="如 苹果"></label>
<label>品种<input id="f-variety" list="dl-variety" placeholder="如 红富士"></label>
<label>产地<input id="f-origin" list="dl-origin" placeholder="如 山东烟台"></label>
<textarea id="f-story" placeholder="产品故事（选填）"></textarea>
</div>
<details class="storage-details"><summary>存储参数（已按种类预设，可展开调整）</summary>
<div class="form-grid" style="margin-top:10px">
<label>常温保存(小时)<input id="f-room" type="number" value="48"></label>
<label>冷藏保存(天)<input id="f-cold" type="number" value="7"></label>
<label>理想温度<input id="f-temp" placeholder="如 0-4"></label>
<label>湿度说明<input id="f-humidity" list="dl-humidity" placeholder="如 避免高温闷放"></label>
</div>
</details>
<div class="form-actions"><button onclick="submitProduct()">保存产品</button>
<button onclick="resetForm()" style="background:#757575">重置</button></div>
<div id="status"></div></div>
"""

_PRODUCTS_JS = """
var editingId="";
var allProducts=[];
var currentActiveSet={};
var productPage=1;
var productPageSize=15;
var filteredProducts=[];
var selectedProductIds=new Set();
var productsPendingRefresh=false;
var lastProductsHash="";
var STORAGE_PRESETS={"苹果":{room_temp_hours:48,cold_storage_days:30,ideal_temperature_c:"0-4",humidity_note:"避免高温闷放，保持通风"},"梨":{room_temp_hours:36,cold_storage_days:20,ideal_temperature_c:"0-5",humidity_note:"常温放置容易变软，建议冷藏并避免挤压"},"橙子":{room_temp_hours:72,cold_storage_days:15,ideal_temperature_c:"5-10",humidity_note:"保持阴凉通风，避免与有异味物品同放"},"柑橘":{room_temp_hours:72,cold_storage_days:15,ideal_temperature_c:"5-10",humidity_note:"保持阴凉通风，避免阳光直射"},"葡萄":{room_temp_hours:24,cold_storage_days:7,ideal_temperature_c:"-1-3",humidity_note:"冷藏保存，避免挤压和受潮"},"桃":{room_temp_hours:24,cold_storage_days:7,ideal_temperature_c:"0-4",humidity_note:"易碰伤，单层摆放并冷藏"},"草莓":{room_temp_hours:12,cold_storage_days:3,ideal_temperature_c:"0-2",humidity_note:"极易变质，立即冷藏，食用前再清洗"},"香蕉":{room_temp_hours:72,cold_storage_days:0,ideal_temperature_c:"12-14",humidity_note:"不宜冷藏，常温避光保存"},"西瓜":{room_temp_hours:120,cold_storage_days:10,ideal_temperature_c:"8-12",humidity_note:"整瓜常温阴凉处，切开后冷藏尽快食用"}};
function applyPresetForKind(kind){var k=String(kind||"").trim();if(!k)return;var inherited=null;for(var i=0;i<allProducts.length;i++){if(allProducts[i].fruit_kind===k&&allProducts[i].storage_profile){inherited=allProducts[i].storage_profile;break;}}var preset=inherited||STORAGE_PRESETS[k];if(!preset)return;var map={"f-room":preset.room_temp_hours,"f-cold":preset.cold_storage_days,"f-temp":preset.ideal_temperature_c,"f-humidity":preset.humidity_note};Object.keys(map).forEach(function(id){var el=document.getElementById(id);if(el&&!el.dataset.touched&&!el.value)el.value=(map[id]!==undefined&&map[id]!==null)?map[id]:"";});}
function syncDatalist(id,values){var dl=document.getElementById(id);if(!dl)return;var seen={};var clean=[];values.forEach(function(v){v=String(v||"").trim();if(v&&!seen[v]){seen[v]=true;clean.push(v);}});clean.sort(function(a,b){return a.localeCompare(b,"zh-Hans");});dl.innerHTML="";clean.forEach(function(v){var o=document.createElement("option");o.value=v;dl.appendChild(o);});}
function refreshFieldDatalists(){syncDatalist("dl-kind",allProducts.map(function(p){return p.fruit_kind;}).concat(Object.keys(STORAGE_PRESETS)));syncDatalist("dl-variety",allProducts.map(function(p){return p.variety;}));syncDatalist("dl-origin",allProducts.map(function(p){return p.origin;}));}
function validateProductId(){var el=document.getElementById("f-id");var hint=document.getElementById("f-id-hint");var val=el.value.trim();if(!val){el.classList.remove("input-warn");hint.textContent="留空将自动生成唯一ID";hint.className="field-hint";return;}if(val===editingId){el.classList.remove("input-warn");hint.textContent="";hint.className="field-hint";return;}var dup=allProducts.some(function(p){return p.product_tag_id===val;});if(dup){el.classList.add("input-warn");hint.textContent="该产品ID已存在";hint.className="field-hint err";}else{el.classList.remove("input-warn");hint.textContent="";hint.className="field-hint";}}
function cloneProduct(id){var p=allProducts.find(function(x){return x.product_tag_id===id;});if(!p)return;editingId="";document.getElementById("form-title").textContent="复制自："+p.display_name;document.getElementById("f-id").value="";document.getElementById("f-name").value=(p.display_name||"")+"（副本）";document.getElementById("f-kind").value=p.fruit_kind||"";document.getElementById("f-variety").value=p.variety||"";document.getElementById("f-origin").value=p.origin||"";var sp=p.storage_profile||{};document.getElementById("f-room").value=sp.room_temp_hours||48;document.getElementById("f-cold").value=sp.cold_storage_days||7;document.getElementById("f-temp").value=sp.ideal_temperature_c||"";document.getElementById("f-humidity").value=sp.humidity_note||"";document.getElementById("f-story").value=p.product_story||"";validateProductId();window.scrollTo({top:document.body.scrollHeight,behavior:"smooth"});}
function loadProducts(options){options=options||{};Promise.all([fetchJson("/api/products"),fetchJson("/api/product-sets/current")]).then(function(results){var newProducts=results[0].products||[];var newActiveSet=results[1].active_product_set||{};var newHash=JSON.stringify(newProducts)+JSON.stringify(newActiveSet.product_tag_ids||[]);allProducts=newProducts;currentActiveSet=newActiveSet;updateFilterOptions(allProducts);refreshFieldDatalists();filteredProducts=filterProducts(allProducts);var pages=Math.max(1,Math.ceil(filteredProducts.length/productPageSize));if(productPage>pages)productPage=pages;if(selectedProductIds.size>0&&!options.forceRender){if(newHash!==lastProductsHash&&lastProductsHash){productsPendingRefresh=true;}updateProductBulkBar();return;}productsPendingRefresh=false;lastProductsHash=newHash;render(filteredProducts,currentActiveSet);updateProductBulkBar();}).catch(function(e){if(selectedProductIds.size>0||document.querySelectorAll('#list .product-item').length>0){showStatus("数据刷新失败："+apiErrorMessage(e),false);return;}document.getElementById("list").innerHTML="<li class='product-item'>加载失败："+esc(apiErrorMessage(e))+"</li>";});}
function applyFilters(){filteredProducts=filterProducts(allProducts);productPage=1;render(filteredProducts,currentActiveSet);}
function changeProductPage(delta){var pages=Math.max(1,Math.ceil(filteredProducts.length/productPageSize));var next=productPage+delta;if(next<1||next>pages)return;productPage=next;render(filteredProducts,currentActiveSet);}
function renderProductPagination(total){var box=document.getElementById("product-pagination");if(!box)return;box.innerHTML="";var pages=Math.max(1,Math.ceil(total/productPageSize));if(pages<=1)return;var prev=document.createElement("button");prev.type="button";prev.textContent="上一页";prev.disabled=productPage<=1;prev.onclick=function(){changeProductPage(-1);};var info=document.createElement("span");info.textContent="第 "+productPage+" / "+pages+" 页";var next=document.createElement("button");next.type="button";next.textContent="下一页";next.disabled=productPage>=pages;next.onclick=function(){changeProductPage(1);};box.appendChild(prev);box.appendChild(info);box.appendChild(next);}
function filterProducts(products){var text=document.getElementById("filter-text").value.trim().toLowerCase();var kind=document.getElementById("filter-kind").value;var status=document.getElementById("filter-status").value;return products.filter(function(p){if(text){var hay=[p.display_name,p.product_tag_id,p.fruit_kind,p.variety,p.origin].map(function(v){return String(v||"").toLowerCase();}).join(" ");if(hay.indexOf(text)<0)return false;}if(kind&&p.fruit_kind!==kind)return false;if(status&&(p.status||"active")!==status)return false;return true;});}
function resetFilters(){["filter-text","filter-kind","filter-status"].forEach(function(id){document.getElementById(id).value="";});applyFilters();}
function updateFilterOptions(products){syncFilterSelect("filter-kind",products.map(function(p){return p.fruit_kind;}),"全部种类");}
function syncFilterSelect(id,values,emptyLabel){var select=document.getElementById(id);var selected=select.value;var seen={};var clean=[];values.forEach(function(value){value=String(value||"").trim();if(value&&!seen[value]){seen[value]=true;clean.push(value);}});clean.sort(function(a,b){return a.localeCompare(b,"zh-Hans");});select.innerHTML="";var empty=document.createElement("option");empty.value="";empty.textContent=emptyLabel;select.appendChild(empty);clean.forEach(function(value){var option=document.createElement("option");option.value=value;option.textContent=value;select.appendChild(option);});select.value=seen[selected]?selected:"";}
function isSeasonalProduct(p){if(typeof p.is_seasonal==="boolean")return p.is_seasonal;var ids=(currentActiveSet&&currentActiveSet.product_tag_ids)||[];return ids.indexOf(p.product_tag_id)>=0;}
function statusInfo(status){var value=status||"active";if(value==="archived")return{label:"停用",className:"status-archived"};return{label:"启用",className:"status-active"};}
function statusButtons(p){var id=esc(p.product_tag_id);var status=p.status||"active";var buttons="";if(status!=="archived")buttons+='<button class="btn-archive" onclick="changeStatus(\\''+id+'\\',\\'archived\\')">停用产品</button>';if(status!=="active")buttons+='<button class="btn-active" onclick="changeStatus(\\''+id+'\\',\\'active\\')">启用产品</button>';return buttons;}
function seasonButtons(p,isSeasonal){var id=esc(p.product_tag_id);if((p.status||"active")!=="active")return"";return isSeasonal?'<button class="btn-archive" onclick="changeSeason(\\''+id+'\\',false)">标记过季</button>':'<button class="btn-active" onclick="changeSeason(\\''+id+'\\',true)">标记应季</button>';}
function viewProductBatches(id){window.location="/admin/products/batches?product_tag_id="+encodeURIComponent(id);}
function toggleProductSelect(id,checked){if(checked)selectedProductIds.add(id);else selectedProductIds.delete(id);syncProductSelectionDom();updateProductBulkBar();}
function syncProductSelectionDom(){document.querySelectorAll('#list .bulk-checkbox').forEach(function(cb){var sel=selectedProductIds.has(cb.dataset.id);cb.checked=sel;var li=cb.closest('.product-item');if(li)li.classList.toggle('is-selected',sel);});}
function selectAllProductsOnPage(){document.querySelectorAll('#list .bulk-checkbox').forEach(function(cb){selectedProductIds.add(cb.dataset.id);});syncProductSelectionDom();updateProductBulkBar();}
function deselectAllProducts(){selectedProductIds.clear();if(productsPendingRefresh){productsPendingRefresh=false;render(filteredProducts,currentActiveSet);}syncProductSelectionDom();updateProductBulkBar();}
function updateProductBulkBar(){var n=selectedProductIds.size;var bar=document.getElementById('product-bulk-bar');bar.classList.toggle('is-visible',n>0);document.getElementById('product-sel-count').textContent='已选 '+n+' 项';var nd=document.getElementById('product-new-data');nd.classList.toggle('visible',productsPendingRefresh&&n>0);document.getElementById('product-refresh-now').style.display=(productsPendingRefresh&&n>0)?'inline-block':'none';}
function refreshProductsNow(){loadProducts({forceRender:true});}
function bulkProductAction(action){var ids=Array.from(selectedProductIds);if(!ids.length)return;if(action==='delete'){var names=ids.map(function(id){var p=allProducts.find(function(x){return x.product_tag_id===id;});return p?p.display_name:id;});if(!confirm('确定删除已选 '+ids.length+' 个产品：'+names.slice(0,5).join('、')+(names.length>5?'……':'')+' ？'))return;}fetchJson('/api/products/bulk-action',{method:'POST',headers:headers(),body:JSON.stringify({action:action,ids:ids})}).then(function(d){if(d.results)d.results.forEach(function(r){if(r.success)selectedProductIds.delete(r.id);});showStatus('批量操作：成功 '+(d.updated||0)+'，失败 '+(d.failed||0)+(d.failed?' ('+((d.results||[]).find(function(r){return!r.success;})||{}).error+')':''),!d.failed);loadProducts({forceRender:true});}).catch(function(e){showStatus('请求失败：'+apiErrorMessage(e),false);});}
function render(products,activeSet){var list=document.getElementById("list");list.innerHTML="";var total=products.length;var summary=document.getElementById("filter-summary");if(!total){summary.textContent=allProducts.length?"无匹配产品":"";var empty=document.createElement("li");empty.className="product-item";empty.textContent=allProducts.length?"无匹配产品":"暂无产品";list.appendChild(empty);renderProductPagination(0);updateProductBulkBar();return;}var start=(productPage-1)*productPageSize;var pageItems=products.slice(start,start+productPageSize);summary.textContent="显示 "+(start+1)+"-"+(start+pageItems.length)+" / 共 "+total+" 个产品（全部 "+allProducts.length+"）";var defaultId=(activeSet&&activeSet.default_product_tag_id)||"";pageItems.forEach(function(p){var li=document.createElement("li");var sel=selectedProductIds.has(p.product_tag_id);li.className="product-item"+(sel?" is-selected":"");var isSeasonal=isSeasonalProduct(p);var isDefault=p.product_tag_id===defaultId;var status=statusInfo(p.status);li.innerHTML='<label class="item-select"><input type="checkbox" class="bulk-checkbox" data-id="'+esc(p.product_tag_id)+'"'+(sel?' checked':'')+' onchange="toggleProductSelect(this.dataset.id,this.checked)"></label><div class="info"><div class="name">'+esc(p.display_name)+'<span class="status-badge '+status.className+'">'+status.label+'</span><span class="badge '+(isSeasonal?'season-on':'season-off')+'">'+(isSeasonal?'应季':'过季')+'</span>'+(isDefault&&isSeasonal?'<span class="badge" style="background:#fff3e0;color:#e65100">默认</span>':'')+'</div><div class="meta">ID: '+esc(p.product_tag_id)+' | '+esc(p.fruit_kind)+' '+esc(p.variety)+' | '+esc(p.origin)+' | 追溯记录 '+(parseInt(p.record_count)||0)+' 条</div></div><div class="actions"><button class="btn-status" onclick="viewProductBatches(\\''+p.product_tag_id+'\\')">查看批次</button><button class="btn-edit" onclick="editProduct(\\''+p.product_tag_id+'\\')">编辑</button><button class="btn-status" onclick="cloneProduct(\\''+p.product_tag_id+'\\')">复制</button></div>';list.appendChild(li);});renderProductPagination(total);updateProductBulkBar();}
function deleteProduct(id,name){if(!confirm("确定删除产品："+name+"？"))return;fetchJson("/api/products/"+encodeURIComponent(id)+"/delete",{method:"POST",headers:headers()}).then(d=>{if(d.ok){showStatus("已删除："+name,true);loadProducts();}else showStatus(d.error,false);}).catch(e=>showStatus("请求失败："+apiErrorMessage(e),false));}
function changeSeason(id,seasonal){fetchJson("/api/products/"+encodeURIComponent(id)+"/season",{method:"POST",headers:headers(),body:JSON.stringify({seasonal:seasonal,default_for_active_set:seasonal})}).then(d=>{if(d.ok){showStatus(seasonal?"已标记应季":"已标记过季",true);loadProducts();}else showStatus(d.error,false);}).catch(e=>showStatus("请求失败："+apiErrorMessage(e),false));}
function changeStatus(id,status){fetchJson("/api/products/"+encodeURIComponent(id)+"/status",{method:"POST",headers:headers(),body:JSON.stringify({status:status})}).then(d=>{if(d.ok){showStatus("状态已更新",true);loadProducts();}else showStatus(d.error,false);}).catch(e=>showStatus("请求失败："+apiErrorMessage(e),false));}
function editProduct(id){var p=allProducts.find(function(x){return x.product_tag_id===id;});if(!p)return;editingId=id;document.getElementById("form-title").textContent="编辑产品："+p.display_name;document.getElementById("f-id").value=p.product_tag_id;document.getElementById("f-name").value=p.display_name||"";document.getElementById("f-kind").value=p.fruit_kind||"";document.getElementById("f-variety").value=p.variety||"";document.getElementById("f-origin").value=p.origin||"";var sp=p.storage_profile||{};document.getElementById("f-room").value=sp.room_temp_hours||48;document.getElementById("f-cold").value=sp.cold_storage_days||7;document.getElementById("f-temp").value=sp.ideal_temperature_c||"";document.getElementById("f-humidity").value=sp.humidity_note||"";["f-room","f-cold","f-temp","f-humidity"].forEach(function(fid){document.getElementById(fid).dataset.touched="1";});document.getElementById("f-story").value=p.product_story||"";validateProductId();window.scrollTo({top:document.body.scrollHeight,behavior:"smooth"});}
function resetForm(){editingId="";document.getElementById("form-title").textContent="添加新产品";["f-id","f-name","f-kind","f-variety","f-origin","f-story","f-temp","f-humidity"].forEach(function(id){document.getElementById(id).value="";});document.getElementById("f-room").value=48;document.getElementById("f-cold").value=7;["f-room","f-cold","f-temp","f-humidity"].forEach(function(id){delete document.getElementById(id).dataset.touched;});var hint=document.getElementById("f-id-hint");if(hint){hint.textContent="留空将自动生成唯一ID";hint.className="field-hint";}document.getElementById("f-id").classList.remove("input-warn");}
function submitProduct(){var productId=document.getElementById("f-id").value;var existingProduct=allProducts.find(function(p){return p.product_tag_id===productId;});var body={product_tag_id:productId,display_name:document.getElementById("f-name").value,fruit_kind:document.getElementById("f-kind").value,variety:document.getElementById("f-variety").value,origin:document.getElementById("f-origin").value,product_story:document.getElementById("f-story").value,storage_profile:{room_temp_hours:parseInt(document.getElementById("f-room").value)||48,cold_storage_days:parseInt(document.getElementById("f-cold").value)||7,ideal_temperature_c:document.getElementById("f-temp").value,humidity_note:document.getElementById("f-humidity").value}};body.activate=!existingProduct;fetchJson("/api/products",{method:"POST",headers:headers(),body:JSON.stringify(body)}).then(d=>{if(d.ok){showStatus(d.created?"产品已添加":"产品已更新",true);resetForm();loadProducts();}else showStatus(d.error,false);}).catch(e=>showStatus("请求失败："+apiErrorMessage(e),false));}
loadProducts();
document.getElementById("filter-text").addEventListener("input",applyFilters);
document.getElementById("filter-kind").addEventListener("change",applyFilters);
document.getElementById("filter-status").addEventListener("change",applyFilters);
document.getElementById("f-id").addEventListener("input",validateProductId);
document.getElementById("f-kind").addEventListener("change",function(){applyPresetForKind(this.value);});
document.getElementById("f-kind").addEventListener("blur",function(){applyPresetForKind(this.value);});
["f-room","f-cold","f-temp","f-humidity"].forEach(function(fid){document.getElementById(fid).addEventListener("input",function(){this.dataset.touched="1";});});
document.addEventListener("visibilitychange",function(){if(!document.hidden)loadProducts();});
var productsPoller=makePoller(loadProducts,30000);productsPoller.start();
"""


def products_page() -> str:
    return admin_page("产品管理 - 产品仓库管理", "products", _PRODUCTS_BODY, _PRODUCTS_JS)


_BATCHES_BODY = """
<h1>批次管理</h1>
<div class="batch-filters" aria-label="批次筛选">
<h3>查找批次</h3>
<div class="batch-filter-grid">
<label>关键词<input type="search" id="batch-filter-text" placeholder="批次号、产品名、备注"></label>
<label>所属产品<select id="batch-filter-product"><option value="">全部产品</option></select></label>
<label>批次状态<select id="batch-filter-status"><option value="">全部状态</option><option value="in_stock">在库</option><option value="expiring">即将过期</option><option value="expired">已过期</option><option value="out_of_stock">已售罄</option></select></label>
<label>采收日期从<input id="batch-filter-harvest-from" type="date"></label>
<label>采收日期至<input id="batch-filter-harvest-to" type="date"></label>
<div class="batch-filter-actions"><button type="button" id="batch-filter-reset" onclick="resetBatchFilters()">重置批次筛选</button></div>
</div>
<div class="filter-summary" id="batch-filter-summary"></div>
</div>
<div class="bulk-action-bar" id="batch-bulk-bar" aria-live="polite">
<span class="bulk-count" id="batch-sel-count">已选 0 项</span>
<button type="button" class="btn-secondary" onclick="selectAllBatchesOnPage()">选择本页</button>
<button type="button" class="btn-secondary" onclick="deselectAllBatches()">取消选择</button>
<button type="button" class="btn-archive" onclick="bulkBatchAction('out_of_stock')">批量售罄</button>
<button type="button" class="btn-del" onclick="bulkBatchAction('delete')">批量删除</button>
<span class="bulk-spacer"></span>
<span class="bulk-new-data" id="batch-new-data">有新数据</span>
<button type="button" class="btn-secondary" id="batch-refresh-now" style="display:none" onclick="refreshBatchesNow()">刷新列表</button>
</div>
<ul class="batch-list" id="batch-list"></ul>
<div class="batch-pagination" id="batch-pagination"></div>
<div class="form-section"><h2>新增批次</h2>
<div class="form-grid">
<label>产品<select id="b-product"></select></label>
<div class="field"><span class="field-label">批次号</span><div class="input-with-btn"><input id="b-id" placeholder="选择产品后自动生成"><button type="button" class="mini-btn" onclick="regenBatchId()">重新生成</button></div><div class="field-hint" id="b-id-hint"></div></div>
<div class="field"><span class="field-label">数量</span><div class="qty-stepper"><button type="button" onclick="stepQty(-1)">−</button><input id="b-quantity" type="number" min="1" value="1"><button type="button" onclick="stepQty(1)">＋</button></div><div class="chip-row"><span class="chip" onclick="setQty(10)">10</span><span class="chip" onclick="setQty(20)">20</span><span class="chip" onclick="setQty(50)">50</span><span class="chip" onclick="setQty(100)">100</span></div></div>
<div class="field"><span class="field-label">采收时间</span><input id="b-harvest" type="datetime-local"><div class="chip-row"><span class="chip" onclick="setHarvest('today')">今天 08:00</span><span class="chip" onclick="setHarvest('yesterday')">昨天 08:00</span><span class="chip" onclick="setHarvest('now')">此刻</span></div></div>
<textarea id="b-note" placeholder="批次备注（选填）"></textarea>
</div>
<div class="form-actions"><button onclick="addBatch()">新增批次</button></div>
<div id="status"></div></div>
"""

_BATCHES_JS = """
var allProducts=[];
var allBatches=[];
var currentActiveSet={};
var batchPagination={page:1,page_size:20,total:0,pages:1};
var selectedBatchIds=new Set();
var batchesPendingRefresh=false;
var lastBatchesHash="";
var initProductId=new URLSearchParams(location.search).get("product_tag_id")||"";
function pad2(n){return (n<10?"0":"")+n;}
function localDatetimeValue(d){return d.getFullYear()+"-"+pad2(d.getMonth()+1)+"-"+pad2(d.getDate())+"T"+pad2(d.getHours())+":"+pad2(d.getMinutes());}
function dtLocalToServer(v){if(!v)return "";var s=String(v).replace("T"," ");return s.length===16?s+":00":s;}
function setHarvest(which){var d=new Date();if(which==="now"){document.getElementById("b-harvest").value=localDatetimeValue(d);fetchNextBatchId();return;}if(which==="yesterday")d.setDate(d.getDate()-1);d.setHours(8,0,0,0);document.getElementById("b-harvest").value=localDatetimeValue(d);fetchNextBatchId();}
function setQty(n){document.getElementById("b-quantity").value=n;}
function stepQty(delta){var el=document.getElementById("b-quantity");var n=(parseInt(el.value)||0)+delta;if(n<1)n=1;el.value=n;}
function fetchNextBatchId(){var pid=document.getElementById("b-product").value;if(!pid){document.getElementById("b-id").value="";return;}var hv=document.getElementById("b-harvest").value;var dateStr=hv?hv.slice(0,10):"";var url="/api/batches/next-id?product_tag_id="+encodeURIComponent(pid);if(dateStr)url+="&date="+encodeURIComponent(dateStr);fetchJson(url).then(function(d){if(d.ok){document.getElementById("b-id").value=d.suggested_batch_id;validateBatchId();}}).catch(function(){});}
function regenBatchId(){fetchNextBatchId();}
function validateBatchId(){var el=document.getElementById("b-id");var hint=document.getElementById("b-id-hint");var val=el.value.trim();if(!val){el.classList.remove("input-warn");hint.textContent="";hint.className="field-hint";return;}var dup=allBatches.some(function(b){return b.batch_id===val;});if(dup){el.classList.add("input-warn");hint.textContent="批次号已存在，请修改或重新生成";hint.className="field-hint err";}else{el.classList.remove("input-warn");hint.textContent="";hint.className="field-hint";}}
function isSeasonalProduct(p){if(typeof p.is_seasonal==="boolean")return p.is_seasonal;var ids=(currentActiveSet&&currentActiveSet.product_tag_ids)||[];return ids.indexOf(p.product_tag_id)>=0;}
function updateBatchProductOptions(products){var select=document.getElementById("b-product");var selected=select.value;select.innerHTML="";products.filter(function(p){return (p.status||"active")==="active"&&isSeasonalProduct(p);}).forEach(function(p){var option=document.createElement("option");option.value=p.product_tag_id;option.textContent=p.display_name+" ("+p.product_tag_id+")";select.appendChild(option);});if(selected)select.value=selected;}
function updateBatchFilterOptions(products){var select=document.getElementById("batch-filter-product");var selected=select.value;select.innerHTML="";var empty=document.createElement("option");empty.value="";empty.textContent="全部产品";select.appendChild(empty);products.forEach(function(p){var option=document.createElement("option");option.value=p.product_tag_id;option.textContent=p.display_name+" ("+p.product_tag_id+")"+((p.status||"active")==="archived"?" - 停用":"");select.appendChild(option);});select.value=products.some(function(p){return p.product_tag_id===selected;})?selected:"";}
function batchStatusInfo(batch){if(batch.status==="out_of_stock")return{label:"已售罄",className:"status-disabled"};if(batch.is_expired||batch.status==="expired")return{label:"已过期",className:"batch-expired"};if(batch.is_expiring_soon)return{label:"即将过期",className:"batch-expiring"};return{label:"在库",className:"batch-ok"};}
function formatHours(value){var n=parseFloat(value)||0;return n.toFixed(n<10?1:0);}
function batchQuery(page){var params=new URLSearchParams();params.set("page",page||1);params.set("page_size",batchPagination.page_size||20);var text=document.getElementById("batch-filter-text").value.trim();var productId=document.getElementById("batch-filter-product").value;var status=document.getElementById("batch-filter-status").value;var from=document.getElementById("batch-filter-harvest-from").value;var to=document.getElementById("batch-filter-harvest-to").value;if(text)params.set("search",text);if(productId)params.set("product_tag_id",productId);if(status)params.set("status",status);if(from)params.set("harvest_from",from);if(to)params.set("harvest_to",to);return params.toString();}
function toggleBatchSelect(id,checked){if(checked)selectedBatchIds.add(id);else selectedBatchIds.delete(id);syncBatchSelectionDom();updateBatchBulkBar();}
function syncBatchSelectionDom(){document.querySelectorAll('#batch-list .bulk-checkbox').forEach(function(cb){var sel=selectedBatchIds.has(cb.dataset.id);cb.checked=sel;var li=cb.closest('.batch-item');if(li)li.classList.toggle('is-selected',sel);});}
function selectAllBatchesOnPage(){document.querySelectorAll('#batch-list .bulk-checkbox').forEach(function(cb){selectedBatchIds.add(cb.dataset.id);});syncBatchSelectionDom();updateBatchBulkBar();}
function deselectAllBatches(){selectedBatchIds.clear();if(batchesPendingRefresh){batchesPendingRefresh=false;renderBatches(allBatches,allProducts);}syncBatchSelectionDom();updateBatchBulkBar();}
function updateBatchBulkBar(){var n=selectedBatchIds.size;var bar=document.getElementById('batch-bulk-bar');bar.classList.toggle('is-visible',n>0);document.getElementById('batch-sel-count').textContent='已选 '+n+' 项';var nd=document.getElementById('batch-new-data');nd.classList.toggle('visible',batchesPendingRefresh&&n>0);document.getElementById('batch-refresh-now').style.display=(batchesPendingRefresh&&n>0)?'inline-block':'none';}
function refreshBatchesNow(){loadBatchesPage(batchPagination.page,{forceRender:true});}
function bulkBatchAction(action){var ids=Array.from(selectedBatchIds);if(!ids.length)return;if(action==='delete'){if(!confirm('确定删除已选 '+ids.length+' 个批次？'))return;}fetchJson('/api/batches/bulk-action',{method:'POST',headers:headers(),body:JSON.stringify({action:action,ids:ids})}).then(function(d){if(d.results)d.results.forEach(function(r){if(r.success)selectedBatchIds.delete(r.id);});showStatus('批量操作：成功 '+(d.updated||0)+'，失败 '+(d.failed||0)+(d.failed?' ('+((d.results||[]).find(function(r){return!r.success;})||{}).error+')':''),!d.failed);loadBatchesPage(batchPagination.page,{forceRender:true});}).catch(function(e){showStatus('请求失败：'+apiErrorMessage(e),false);});}
function loadBatchesPage(page,options){options=options||{};fetchJson("/api/batches?"+batchQuery(page)).then(function(data){var newBatches=data.batches||[];var pagination=data.pagination||{};var newHash=JSON.stringify(newBatches.map(function(b){return [b.batch_id,b.product_tag_id,b.quantity,b.status,b.harvest_time,b.note];}));batchPagination={page:pagination.page||page||1,page_size:pagination.page_size||20,total:pagination.total||0,pages:pagination.pages||1};allBatches=newBatches;if(selectedBatchIds.size>0&&!options.forceRender){if(newHash!==lastBatchesHash&&lastBatchesHash){batchesPendingRefresh=true;}document.getElementById("batch-filter-summary").textContent=batchPagination.total?"显示第 "+batchPagination.page+" / "+batchPagination.pages+" 页，共 "+batchPagination.total+" 个批次":"";updateBatchBulkBar();return;}batchesPendingRefresh=false;lastBatchesHash=newHash;renderBatches(allBatches,allProducts);document.getElementById("batch-filter-summary").textContent=batchPagination.total?"显示第 "+batchPagination.page+" / "+batchPagination.pages+" 页，共 "+batchPagination.total+" 个批次":"";updateBatchBulkBar();}).catch(function(e){showStatus("批次加载失败："+apiErrorMessage(e),false);});}
function applyBatchFilters(){loadBatchesPage(1);}
function resetBatchFilters(){["batch-filter-text","batch-filter-product","batch-filter-status","batch-filter-harvest-from","batch-filter-harvest-to"].forEach(function(id){document.getElementById(id).value="";});loadBatchesPage(1);}
function changeBatchPage(delta){var next=(batchPagination.page||1)+delta;if(next<1||next>(batchPagination.pages||1))return;loadBatchesPage(next);}
function renderBatchPagination(){var box=document.getElementById("batch-pagination");if(!box)return;box.innerHTML="";if((batchPagination.pages||1)<=1)return;var prev=document.createElement("button");prev.type="button";prev.textContent="上一页";prev.disabled=(batchPagination.page||1)<=1;prev.onclick=function(){changeBatchPage(-1);};var info=document.createElement("span");info.textContent="第 "+(batchPagination.page||1)+" / "+(batchPagination.pages||1)+" 页";var next=document.createElement("button");next.type="button";next.textContent="下一页";next.disabled=(batchPagination.page||1)>=(batchPagination.pages||1);next.onclick=function(){changeBatchPage(1);};box.appendChild(prev);box.appendChild(info);box.appendChild(next);}
function renderBatches(batches,products){var list=document.getElementById("batch-list");var names={};products.forEach(function(p){names[p.product_tag_id]=p.display_name;});list.innerHTML="";if(!batches.length){var empty=document.createElement("li");empty.className="batch-item";empty.textContent=batchPagination.total?"无匹配批次":"暂无批次";list.appendChild(empty);renderBatchPagination();updateBatchBulkBar();return;}batches.forEach(function(b){var li=document.createElement("li");var info=batchStatusInfo(b);var sel=selectedBatchIds.has(b.batch_id);li.className="batch-item"+(sel?" is-selected":"");li.innerHTML='<label class="item-select"><input type="checkbox" class="bulk-checkbox" data-id="'+esc(b.batch_id)+'"'+(sel?' checked':'')+' onchange="toggleBatchSelect(this.dataset.id,this.checked)"></label><div class="info"><div class="name">'+esc(b.batch_id)+'<span class="status-badge '+info.className+'">'+info.label+'</span></div><div class="meta">'+esc(names[b.product_tag_id]||b.product_tag_id)+' | 采收 '+esc(b.harvest_time||"未填")+' | 数量 '+(parseInt(b.quantity)||0)+' | 剩余保鲜时间 '+formatHours(b.hours_remaining)+' 小时 | 到期 '+esc(b.expiry_time||"")+'</div></div><div class="actions"><button class="btn-active" onclick="updateBatchStatus(\\''+b.batch_id+'\\',\\'in_stock\\')">恢复在库</button></div>';list.appendChild(li);});renderBatchPagination();updateBatchBulkBar();}
function addBatch(){var body={batch_id:document.getElementById("b-id").value.trim(),product_tag_id:document.getElementById("b-product").value,quantity:parseInt(document.getElementById("b-quantity").value)||0,harvest_time:dtLocalToServer(document.getElementById("b-harvest").value),note:document.getElementById("b-note").value};fetchJson("/api/batches",{method:"POST",headers:headers(),body:JSON.stringify(body)}).then(d=>{if(d.ok){showStatus("批次已添加",true);document.getElementById("b-note").value="";document.getElementById("b-quantity").value=1;loadBatchesPage(batchPagination.page);fetchNextBatchId();}else showStatus(d.error,false);}).catch(e=>showStatus("请求失败："+apiErrorMessage(e),false));}
function updateBatchStatus(id,status){var body={status:status};if(status==="in_stock"){var q=prompt("请输入补货数量：","50");if(q===null)return;var n=parseInt(q);if(!n||n<=0){showStatus("数量必须大于0",false);return;}body.quantity=n;}fetchJson("/api/batches/"+encodeURIComponent(id)+"/status",{method:"POST",headers:headers(),body:JSON.stringify(body)}).then(d=>{if(d.ok){showStatus("批次状态已更新",true);loadBatchesPage(batchPagination.page);}else showStatus(d.error,false);}).catch(e=>showStatus("请求失败："+apiErrorMessage(e),false));}
function deleteBatch(id){if(!confirm("确定删除批次："+id+"？"))return;fetchJson("/api/batches/"+encodeURIComponent(id)+"/delete",{method:"POST",headers:headers(),body:JSON.stringify({})}).then(d=>{if(d.ok){showStatus("批次已删除",true);loadBatchesPage(batchPagination.page);}else showStatus(d.error,false);}).catch(e=>showStatus("请求失败："+apiErrorMessage(e),false));}
function loadBatchMeta(){return Promise.all([fetchJson("/api/products"),fetchJson("/api/product-sets/current")]).then(function(results){allProducts=results[0].products||[];currentActiveSet=results[1].active_product_set||{};updateBatchProductOptions(allProducts);updateBatchFilterOptions(allProducts);});}
loadBatchMeta().then(function(){if(initProductId){document.getElementById("batch-filter-product").value=initProductId;var sel=document.getElementById("b-product");if(Array.prototype.some.call(sel.options,function(o){return o.value===initProductId;}))sel.value=initProductId;}setHarvest("today");fetchNextBatchId();loadBatchesPage(1);});
document.getElementById("b-product").addEventListener("change",fetchNextBatchId);
document.getElementById("b-harvest").addEventListener("change",fetchNextBatchId);
document.getElementById("b-id").addEventListener("input",validateBatchId);
document.getElementById("batch-filter-text").addEventListener("input",applyBatchFilters);
document.getElementById("batch-filter-product").addEventListener("change",applyBatchFilters);
document.getElementById("batch-filter-status").addEventListener("change",applyBatchFilters);
document.getElementById("batch-filter-harvest-from").addEventListener("change",applyBatchFilters);
document.getElementById("batch-filter-harvest-to").addEventListener("change",applyBatchFilters);
document.addEventListener("visibilitychange",function(){if(!document.hidden)loadBatchesPage(batchPagination.page);});
var batchesPoller=makePoller(function(){loadBatchesPage(batchPagination.page);},30000);batchesPoller.start();
"""


def batches_page() -> str:
    return admin_page("批次管理 - 产品仓库管理", "batches", _BATCHES_BODY, _BATCHES_JS)


_LOG_BODY = """
<h1>操作日志</h1>
<ul class="operation-log" id="operation-log"></ul>
<div class="batch-pagination" id="log-pagination"></div>
"""

_LOG_JS = """
var logItems=[];
var logPage=1;
var logPageSize=20;
var logNames={};
function actionLabel(action){return{add:"新增",update:"更新",delete:"删除",status_change:"状态变更",season_change:"应季变更",batch_add:"新增批次",batch_update:"批次状态",batch_delete:"删除批次",batch_out:"批次出库"}[action]||action||"操作";}
function logProductName(item,names){if(names[item.product_tag_id])return names[item.product_tag_id];var detail=String(item.detail||"");var pos=detail.indexOf("：");return pos>=0?detail.slice(pos+1):(item.product_tag_id||"");}
function changeLogPage(delta){var pages=Math.max(1,Math.ceil(logItems.length/logPageSize));var next=logPage+delta;if(next<1||next>pages)return;logPage=next;renderLogPage();}
function renderLogPagination(total){var box=document.getElementById("log-pagination");if(!box)return;box.innerHTML="";var pages=Math.max(1,Math.ceil(total/logPageSize));if(pages<=1)return;var prev=document.createElement("button");prev.type="button";prev.textContent="上一页";prev.disabled=logPage<=1;prev.onclick=function(){changeLogPage(-1);};var info=document.createElement("span");info.textContent="第 "+logPage+" / "+pages+" 页";var next=document.createElement("button");next.type="button";next.textContent="下一页";next.disabled=logPage>=pages;next.onclick=function(){changeLogPage(1);};box.appendChild(prev);box.appendChild(info);box.appendChild(next);}
function renderLogPage(){var list=document.getElementById("operation-log");list.innerHTML="";if(!logItems.length){var empty=document.createElement("li");empty.textContent="暂无操作记录";list.appendChild(empty);renderLogPagination(0);return;}var start=(logPage-1)*logPageSize;logItems.slice(start,start+logPageSize).forEach(function(item){var li=document.createElement("li");var name=logProductName(item,logNames);li.innerHTML='<span class="log-time">'+esc(item.time)+'</span><span class="log-action">'+esc(actionLabel(item.action))+'</span><span>'+esc(name)+'</span><div class="meta">'+esc(item.detail)+'</div>';list.appendChild(li);});renderLogPagination(logItems.length);}
function loadLog(){Promise.all([fetchJson("/api/products/log"),fetchJson("/api/products")]).then(function(results){var log=results[0].operation_log||[];logItems=log.slice().reverse();logNames={};(results[1].products||[]).forEach(function(p){logNames[p.product_tag_id]=p.display_name;});var pages=Math.max(1,Math.ceil(logItems.length/logPageSize));if(logPage>pages)logPage=pages;renderLogPage();}).catch(function(){});}
loadLog();
document.addEventListener("visibilitychange",function(){if(!document.hidden)loadLog();});
var logPoller=makePoller(loadLog,30000);logPoller.start();
"""


def log_page() -> str:
    return admin_page("操作日志 - 产品仓库管理", "log", _LOG_BODY, _LOG_JS)


_RECORDS_BODY = """
<h1>采集记录查询</h1>
<div class="batch-filters" aria-label="记录筛选">
<h3>查找采集记录</h3>
<div class="batch-filter-grid">
<label>关键词<input type="search" id="rec-filter-text" placeholder="记录ID、产品名、批次号"></label>
<label>所属产品<select id="rec-filter-product"><option value="">全部产品</option></select></label>
<label>批次号<input type="search" id="rec-filter-batch" placeholder="批次号关键词"></label>
<label>水果种类<select id="rec-filter-kind"><option value="">全部种类</option></select></label>
<label>打包日期从<input id="rec-filter-from" type="date"></label>
<label>打包日期至<input id="rec-filter-to" type="date"></label>
<label>记录阶段<select id="rec-filter-stage"><option value="">全部</option><option value="uploaded">已上传</option><option value="generated">已生成</option><option value="scanned">已扫码</option></select></label>
<div class="batch-filter-actions"><button type="button" onclick="resetRecordFilters()">重置筛选</button></div>
</div>
<div class="filter-summary" id="rec-filter-summary"></div>
</div>
<table class="record-table">
<thead><tr><th>二维码</th><th>记录ID</th><th>产品</th><th>批次</th><th>采收时间</th><th>打包时间</th><th>扫码</th><th>记录阶段</th><th>操作</th></tr></thead>
<tbody id="rec-tbody"></tbody>
</table>
<div class="batch-pagination" id="record-pagination"></div>
<div id="status"></div>
<div class="record-modal" id="record-modal"><div class="modal-card" id="record-modal-card"></div></div>
"""

_RECORDS_JS = """
var recProducts=[];
var recPagination={page:1,page_size:20,total:0,pages:1};
var recDetailCache={};
function recQuery(page){var params=new URLSearchParams();params.set("page",page||1);params.set("page_size",recPagination.page_size||20);var text=document.getElementById("rec-filter-text").value.trim();var product=document.getElementById("rec-filter-product").value;var batch=document.getElementById("rec-filter-batch").value.trim();var kind=document.getElementById("rec-filter-kind").value;var from=document.getElementById("rec-filter-from").value;var to=document.getElementById("rec-filter-to").value;var stage=document.getElementById("rec-filter-stage").value;if(text)params.set("search",text);if(product)params.set("product_tag_id",product);if(batch)params.set("batch_id",batch);if(kind)params.set("kind",kind);if(from)params.set("complete_from",from);if(to)params.set("complete_to",to);if(stage)params.set("stage",stage);return params.toString();}
function loadRecordsPage(page){fetchJson("/api/admin/records?"+recQuery(page)).then(function(data){var records=data.records||[];var pg=data.pagination||{};recPagination={page:pg.page||page||1,page_size:pg.page_size||20,total:pg.total||0,pages:pg.pages||1};renderRecords(records);document.getElementById("rec-filter-summary").textContent=recPagination.total?"显示第 "+recPagination.page+" / "+recPagination.pages+" 页，共 "+recPagination.total+" 条记录":"";}).catch(function(e){showStatus("记录加载失败："+apiErrorMessage(e),false);});}
function applyRecordFilters(){loadRecordsPage(1);}
function resetRecordFilters(){["rec-filter-text","rec-filter-product","rec-filter-batch","rec-filter-kind","rec-filter-from","rec-filter-to","rec-filter-stage"].forEach(function(id){document.getElementById(id).value="";});loadRecordsPage(1);}
function changeRecordPage(delta){var next=(recPagination.page||1)+delta;if(next<1||next>(recPagination.pages||1))return;loadRecordsPage(next);}
function recStageLabel(rec){if(rec.record_stage_label)return rec.record_stage_label;var count=parseInt(rec.scan_count)||0;if(count>0)return "已扫码";if(rec.qr_file||rec.complete_time||rec.package_time)return "已生成";return "已上传";}
function recStageBadge(rec){var stage=rec.record_stage||"";var label=recStageLabel(rec);var klass=stage==="scanned"?"status-active":(stage==="generated"?"status-pending":"status-disabled");return '<span class="status-badge '+klass+'">'+esc(label)+'</span>';}
function recQrThumb(rec){var qr=rec.qr_file?String(rec.qr_file).replace(/^generated\\//,""):"";if(!qr)return '<span style="color:#bbb">无</span>';return '<img class="qr-thumb" src="/generated/'+encodeURIComponent(qr)+'" alt="QR" loading="lazy">';}
function renderRecords(records){recDetailCache={};var tbody=document.getElementById("rec-tbody");tbody.innerHTML="";if(!records.length){var tr=document.createElement("tr");tr.innerHTML='<td colspan="9" class="record-empty">'+(recPagination.total?"无匹配记录":"暂无采集记录")+'</td>';tbody.appendChild(tr);renderRecordPagination();return;}records.forEach(function(rec){recDetailCache[rec.id]=rec;var tr=document.createElement("tr");tr.innerHTML='<td>'+recQrThumb(rec)+'</td>'+'<td class="rid">'+esc(rec.id)+'</td>'+'<td>'+esc(rec.display_name||rec.kind||"")+'</td>'+'<td>'+esc(rec.batch_id||"-")+'</td>'+'<td>'+esc(rec.harvest_time||"-")+'</td>'+'<td>'+esc(rec.package_time||rec.complete_time||"-")+'</td>'+'<td>'+(parseInt(rec.scan_count)||0)+'</td>'+'<td>'+recStageBadge(rec)+'</td>'+'<td><button class="btn-view" onclick="openRecordDetail(\\''+esc(rec.id)+'\\')">查看详情</button></td>';tbody.appendChild(tr);});renderRecordPagination();}
function renderRecordPagination(){var box=document.getElementById("record-pagination");box.innerHTML="";if((recPagination.pages||1)<=1)return;var prev=document.createElement("button");prev.type="button";prev.textContent="上一页";prev.disabled=(recPagination.page||1)<=1;prev.onclick=function(){changeRecordPage(-1);};var info=document.createElement("span");info.textContent="第 "+(recPagination.page||1)+" / "+(recPagination.pages||1)+" 页";var next=document.createElement("button");next.type="button";next.textContent="下一页";next.disabled=(recPagination.page||1)>=(recPagination.pages||1);next.onclick=function(){changeRecordPage(1);};box.appendChild(prev);box.appendChild(info);box.appendChild(next);}
function modalItem(label,value){return '<div class="modal-item"><span>'+esc(label)+'</span><strong>'+esc(value||"-")+'</strong></div>';}
function renderRecordModal(rec,events){var qr=rec.qr_file?String(rec.qr_file).replace(/^generated\\//,""):"";var qrBlock=qr?'<img class="modal-qr" src="/generated/'+encodeURIComponent(qr)+'" alt="QR">':'<p style="color:#999">无二维码</p>';var photos=(rec.photos||[]).filter(function(p){return p&&p.name;});var photoHtml=photos.length?photos.map(function(p){return '<img src="/uploads/'+encodeURIComponent(p.name)+'" alt="photo" loading="lazy">';}).join(""):'<p style="color:#999">无照片</p>';var conf=rec.product_confirmed?("已确认"+(rec.product_confirmed_by?("（"+rec.product_confirmed_by+"）"):"")):"未确认";var rec_n=(rec.recognition&&Object.keys(rec.recognition).length)?JSON.stringify(rec.recognition):"无";var ai=rec.ai_advice||{};var aiText=ai.consumer_tip?ai.consumer_tip:((ai.summary)?ai.summary:"无");var evList=(events||[]).map(function(ev){return '<li><span class="ev-src">'+esc(ev.source||ev.action||"event")+'</span>'+esc(ev.upload_time||ev.complete_time||ev.scan_time||ev.time||"")+'</li>';}).join("")||'<li style="color:#999">无事件</li>';var grid=modalItem("记录ID",rec.id)+modalItem("产品",rec.display_name||rec.kind)+modalItem("产品标签",rec.product_tag_id)+modalItem("批次号",rec.batch_id)+modalItem("水果种类",rec.kind)+modalItem("记录阶段",recStageLabel(rec))+modalItem("产品确认状态",conf)+modalItem("采集时间",rec.upload_time)+modalItem("采收时间",rec.harvest_time)+modalItem("打包时间",rec.package_time||rec.complete_time)+modalItem("最后扫码",rec.last_scan_time)+modalItem("扫码次数",String(parseInt(rec.scan_count)||0))+modalItem("识别结果",rec_n);return '<div class="modal-head"><h2>记录详情</h2><button class="modal-close" onclick="closeRecordModal()">×</button></div>'+'<div class="modal-grid">'+grid+'</div>'+'<div class="modal-section"><h3>二维码</h3>'+qrBlock+'<a class="modal-link" href="/view/'+encodeURIComponent(rec.id)+'" target="_blank" rel="noopener">查看消费者页 →</a></div>'+'<div class="modal-section"><h3>产品照片</h3><div class="modal-photos">'+photoHtml+'</div></div>'+'<div class="modal-section"><h3>AI 建议</h3><p style="color:#555;line-height:1.6">'+esc(aiText)+'</p></div>'+'<div class="modal-section"><h3>事件流水</h3><ul class="event-list">'+evList+'</ul></div>';}
function openRecordDetail(id){var card=document.getElementById("record-modal-card");var modal=document.getElementById("record-modal");card.innerHTML='<div class="modal-head"><h2>记录详情</h2><button class="modal-close" onclick="closeRecordModal()">×</button></div><p style="color:#888">加载中…</p>';modal.classList.add("open");fetchJson("/api/admin/records/"+encodeURIComponent(id)).then(function(data){if(!data.ok){card.innerHTML='<div class="modal-head"><h2>记录详情</h2><button class="modal-close" onclick="closeRecordModal()">×</button></div><p style="color:#c62828">'+esc(data.error||"记录不存在")+'</p>';return;}card.innerHTML=renderRecordModal(data.record||recDetailCache[id]||{},data.events||[]);}).catch(function(e){card.innerHTML='<div class="modal-head"><h2>记录详情</h2><button class="modal-close" onclick="closeRecordModal()">×</button></div><p style="color:#c62828">加载失败：'+esc(apiErrorMessage(e))+'</p>';});}
function closeRecordModal(){document.getElementById("record-modal").classList.remove("open");}
function fillRecordFilterOptions(products){var prodSel=document.getElementById("rec-filter-product");var kindSel=document.getElementById("rec-filter-kind");var kinds={};products.forEach(function(p){var o=document.createElement("option");o.value=p.product_tag_id;o.textContent=p.display_name+" ("+p.product_tag_id+")";prodSel.appendChild(o);var k=String(p.fruit_kind||"").trim();if(k)kinds[k]=true;});Object.keys(kinds).sort(function(a,b){return a.localeCompare(b,"zh-Hans");}).forEach(function(k){var o=document.createElement("option");o.value=k;o.textContent=k;kindSel.appendChild(o);});}
function initRecordsPage(){fetchJson("/api/products").then(function(d){recProducts=d.products||[];fillRecordFilterOptions(recProducts);}).catch(function(){}).finally(function(){loadRecordsPage(1);});}
document.getElementById("rec-filter-text").addEventListener("input",applyRecordFilters);
document.getElementById("rec-filter-product").addEventListener("change",applyRecordFilters);
document.getElementById("rec-filter-batch").addEventListener("input",applyRecordFilters);
document.getElementById("rec-filter-kind").addEventListener("change",applyRecordFilters);
document.getElementById("rec-filter-from").addEventListener("change",applyRecordFilters);
document.getElementById("rec-filter-to").addEventListener("change",applyRecordFilters);
document.getElementById("rec-filter-stage").addEventListener("change",applyRecordFilters);
document.getElementById("record-modal").addEventListener("click",function(e){if(e.target===this)closeRecordModal();});
document.addEventListener("keydown",function(e){if(e.key==="Escape")closeRecordModal();});
initRecordsPage();
document.addEventListener("visibilitychange",function(){if(!document.hidden)loadRecordsPage(recPagination.page);});
var recordsPoller=makePoller(function(){loadRecordsPage(recPagination.page);},30000);recordsPoller.start();
"""


def records_page() -> str:
    return admin_page("采集记录查询 - 产品仓库管理", "records", _RECORDS_BODY, _RECORDS_JS, wide=True)



def render_admin_page(path: str) -> str:
    builders = {
        "/admin/products": dashboard_page,
        "/admin/products/dashboard": dashboard_page,
        "/admin/products/products": products_page,
        "/admin/products/batches": batches_page,
        "/admin/products/log": log_page,
        "/admin/products/records": records_page,
    }
    return builders.get(path, dashboard_page)()
