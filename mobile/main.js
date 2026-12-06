"ui";
/**
 * 黑貓維茲 禮物盒領取／自動販賣（AutoJs6 版）
 * 由電腦版 wiz_auto 改寫：在模擬器（Android）內直接截圖與點擊，不需要電腦 ADB。
 *
 * 功能：
 *   1. 禮物盒領取勾選的卡片（篩選精靈、往下捲動、換頁、從第一頁／目前頁數開始）
 *   2. 背包滿時自動到喵蓮社販賣，再跳回原頁繼續領取
 *   3. 單獨販售喵蓮社「販售卡片」清單全部
 *
 * 座標以 1080x1920 為基準、按鈕圖片以寬 720 為基準，會依實際解析度換算。
 */

var GAME_PACKAGE = "tw.sonet.wiz";
var ROOT = (function () {
    // 一般執行時是腳本所在資料夾；打包成 APK 後是 App 內解壓出的專案資料夾
    var cands = [files.cwd()];
    try { cands.push(engines.myEngine().cwd()); } catch (e) {}
    try { cands.push(files.getSdcardPath() + "/脚本/wiz_mobile"); } catch (e) {}
    for (var i = 0; i < cands.length; i++) {
        if (cands[i] && files.exists(files.join(cands[i], "cards.json"))) return cands[i];
    }
    return cands[0];
})();
var ASSET = files.join(ROOT, "assets");
var CARD_DIR = files.join(ROOT, "card");
var store = storages.create("wiz_auto");

// ------------------------------------------------------------------ 設定
var CFG = {
    matchThreshold: 0.85,
    iconThreshold: 0.75,       // 圖示（臉部）比對分數門檻
    textConfirmMin: 0.65,      // 分數在這和門檻之間時，用 OCR 讀卡名確認；低於這個直接忽略
    nameMatchRatio: 0.8,
    drumDelay: 500,            // 分頁滾輪每格點擊間隔
    sellPoll: 50,              // 販售：截圖間隔（毫秒）
    sellRetap: 500,            // 販售：同一按鈕最快多久可再點一次
    sellEmptyAfter: 3000,      // 販售：點卡片後幾毫秒都沒出現按鈕就當作清單空了
    sellEmptyWait: 6000,       // 販售：清單空白超過這麼久，就算沒看到「0 / 0」也結束
    bottomStd: 28,             // 清單下方是否只剩底圖（色彩標準差門檻）
    claimTimeout: 10000,
    sameRetry: 8,              // 點擊後畫面沒變時最多連續重試幾次（相同卡片接連出現）
    scrollPx: 470,
    scrollMs: 1600,            // 拖曳時間（越大越慢）
    scrollHoldMs: 600,         // 拖到終點後停住的時間，避免慣性
    maxScrollsPerPage: 15,
    pageDelay: 1000,
    afterSellDelay: 1500,
    maxSell: 999
};

// 1080x1920 基準座標
var POS = {
    filterBtn: [762, 447],
    spirit: [852, 908],
    pageCounter: [540, 1580],
    drumX: [410, 545, 680],
    drumUp: 765, drumDown: 1030,
    sellFirst: [138, 887],
    btnMaxY: 1500,
    listArea: [520, 1500],
    textX: [250, 730],
    iconArea: [40, -140, 255, 75],
    iconSize: 177,
    iconCrop: [0.18, 0.12, 0.80, 0.72],   // 只比對圖示中間的人物臉部（外框、屬性球、A/S 字樣每張同屬性卡都一樣）
    nameBox: [250, -112, 730, -45],       // 卡名列：相對「領取」鈕中心 y
    giftBottomY: [1300, 1500],            // 清單到底時這段只剩底圖
    sellHalf: 88,
    sellCountBox: [495, 1465, 590, 1515]  // 販售清單下方「0 / 0」
};

var ELEM_COLOR = { "火": "#d03020", "水": "#2060d0", "雷": "#b08800" };
var ELEM_ICON = { "火": "🔥", "水": "💧", "雷": "⚡" };
var RANK_ORDER = { "L": 0, "SS": 1, "S": 2, "A": 3, "B": 4 };
var ELEMS = ["火", "水", "雷"];

// ------------------------------------------------------------------ 卡片資料
var meta = {};
try { meta = JSON.parse(files.read(files.join(ROOT, "cards.json"))); } catch (e) { meta = {}; }
var allCards = [];
(function loadCards() {
    var saved = store.get("selected", null);
    var list = files.exists(CARD_DIR) ? files.listDir(CARD_DIR) : [];
    for (var i = 0; i < list.length; i++) {
        var f = list[i];
        var m = /^(.*)\.(webp|png|jpg|jpeg)$/i.exec(f);
        if (!m) continue;
        var name = m[1];
        var dupIdx = -1;
        for (var k = 0; k < allCards.length; k++) if (allCards[k].name === name) dupIdx = k;
        if (dupIdx >= 0) {
            // 同名多個檔（舊的 .webp 與新的 .png）：留檔案較大的那個（畫質較好）
            if (files.exists(files.join(CARD_DIR, f)) &&
                new java.io.File(files.join(CARD_DIR, f)).length() > new java.io.File(allCards[dupIdx].path).length()) {
                allCards[dupIdx].path = files.join(CARD_DIR, f);
                allCards[dupIdx].icon = "file://" + allCards[dupIdx].path;
            }
            continue;
        }
        var info = meta[name] || { rank: "?", elem: "?" };
        allCards.push({
            name: name,
            path: files.join(CARD_DIR, f),
            icon: "file://" + files.join(CARD_DIR, f),
            rank: info.rank, elem: info.elem,
            label: info.rank + "・" + (ELEM_ICON[info.elem] || "") + info.elem,
            color: ELEM_COLOR[info.elem] || "#888888",
            checked: saved ? saved.indexOf(name) >= 0 : info.rank === "S"
        });
    }
    allCards.sort(function (a, b) {
        var ra = RANK_ORDER[a.rank] !== undefined ? RANK_ORDER[a.rank] : 9;
        var rb = RANK_ORDER[b.rank] !== undefined ? RANK_ORDER[b.rank] : 9;
        if (ra !== rb) return ra - rb;
        var ea = ELEMS.indexOf(a.elem), eb = ELEMS.indexOf(b.elem);
        if (ea < 0) ea = 9; if (eb < 0) eb = 9;
        if (ea !== eb) return ea - eb;
        return a.name < b.name ? -1 : 1;
    });
})();

// ------------------------------------------------------------------ 介面
ui.layout(
    '<vertical padding="8">' +
    '  <text text="黑貓維茲 禮物盒領取" textSize="18sp" textStyle="bold"/>' +
    '  <horizontal>' +
    '    <text text="領取起點：" />' +
    '    <radiogroup id="startGroup" orientation="horizontal">' +
    '      <radio id="startFirst" text="第一頁"/>' +
    '      <radio id="startCurrent" text="目前頁數"/>' +
    '    </radiogroup>' +
    '  </horizontal>' +
    '  <checkbox id="sellWhenFull" text="背包滿時自動販賣後繼續領取（未勾選：背包滿就停止）"/>' +
    '  <horizontal>' +
    '    <input id="search" hint="搜尋卡名" w="0" layout_weight="1" textSize="13sp"/>' +
    '    <button id="selAll" text="全選" style="Widget.AppCompat.Button.Small" w="60"/>' +
    '    <button id="selNone" text="全不選" style="Widget.AppCompat.Button.Small" w="70"/>' +
    '  </horizontal>' +
    '  <horizontal>' +
    '    <text text="屬性：" />' +
    '    <radiogroup id="elemGroup" orientation="horizontal">' +
    '      <radio id="eAll" text="全部" checked="true"/><radio id="eFire" text="火"/>' +
    '      <radio id="eWater" text="水"/><radio id="eThunder" text="雷"/>' +
    '    </radiogroup>' +
    '  </horizontal>' +
    '  <horizontal>' +
    '    <text text="顯示：" />' +
    '    <radiogroup id="selGroup" orientation="horizontal">' +
    '      <radio id="sAll" text="全部" checked="true"/><radio id="sOn" text="已選取"/><radio id="sOff" text="未選取"/>' +
    '    </radiogroup>' +
    '  </horizontal>' +
    '  <text id="countText" textColor="#555555"/>' +
    '  <scroll id="cardScroll" w="*" h="0" layout_weight="1">' +
    '    <vertical id="cardBox" w="*"/>' +
    '  </scroll>' +
    '  <horizontal>' +
    '    <button id="btnGift" text="▶ 開始領取" w="0" layout_weight="1"/>' +
    '    <button id="btnSell" text="💰 販售全部" w="0" layout_weight="1"/>' +
    '  </horizontal>' +
    '  <scroll id="logScroll" h="110" bg="#202020">' +
    '    <text id="logText" textColor="#dddddd" textSize="10sp" padding="4"/>' +
    '  </scroll>' +
    '</vertical>'
);

ui.startFirst.checked = store.get("startFirst", true);
ui.startCurrent.checked = !ui.startFirst.checked;
ui.sellWhenFull.checked = store.get("sellWhenFull", false);

var logLines = [];
function L(msg) {
    var t = new Date();
    var line = ("0" + t.getHours()).slice(-2) + ":" + ("0" + t.getMinutes()).slice(-2) + ":" +
        ("0" + t.getSeconds()).slice(-2) + " " + msg;
    console.log(line);
    logLines.push(line);
    if (logLines.length > 80) logLines.shift();
    ui.run(function () {
        ui.logText.setText(logLines.join("\n"));
        ui.logScroll.post(function () { ui.logScroll.fullScroll(130); });
    });
    setFloatyStatus(msg);
}

function visible(c) {
    var kw = String(ui.search.getText()).trim();
    var ef = ui.eFire.checked ? "火" : ui.eWater.checked ? "水" : ui.eThunder.checked ? "雷" : "全部";
    var sf = ui.sOn.checked ? "on" : ui.sOff.checked ? "off" : "all";
    if (kw && c.name.indexOf(kw) < 0) return false;
    if (ef !== "全部" && c.elem !== ef) return false;
    if (sf === "on" && !c.checked) return false;
    if (sf === "off" && c.checked) return false;
    return true;
}

var COLS = 4;
// 依螢幕寬度算出每張卡片的固定寬度（dp），不使用 layout_weight
var CARD_W = (function () {
    try {
        var dm = context.getResources().getDisplayMetrics();
        var dpW = dm.widthPixels / dm.density;
        return Math.max(70, Math.floor((dpW - 16) / COLS) - 4);
    } catch (e) {
        return 120;
    }
})();
var CARD_XML =
    '<vertical w="' + CARD_W + '" padding="3" margin="2" gravity="center_horizontal">' +
    '  <frame w="*" h="64">' +
    '    <img id="img" w="60" h="60" layout_gravity="center"/>' +
    '    <checkbox id="cb" w="26dp" h="26dp" clickable="false" focusable="false" layout_gravity="left|top" marginTop="2dp" marginLeft="-6dp"/>' +
    '  </frame>' +
    '  <text id="nm" w="*" textSize="12sp" textStyle="bold" textColor="#000000" gravity="center" lines="2" ellipsize="end"/>' +
    '</vertical>';

/** 已選取的卡片加上藍紫色外框，未選取為淺灰底 */
var DENS = (function () { try { return context.getResources().getDisplayMetrics().density; } catch (e) { return 2; } })();
function paintCard(v, checked) {
    try {
        var d = new android.graphics.drawable.GradientDrawable();
        d.setColor(colors.parseColor(checked ? "#eef0ff" : "#f2f2f2"));
        if (checked) d.setStroke(Math.round(2.5 * DENS), colors.parseColor("#5b5bd6"));
        d.setCornerRadius(4 * DENS);
        v.setBackground(d);
    } catch (e) { }
}

function makeCardView(c, row) {
    var v = ui.inflate(CARD_XML, row, false);
    v.img.attr("src", c.icon);
    v.nm.setText(c.name);
    v.cb.setChecked(!!c.checked);
    paintCard(v, !!c.checked);
    v.on("click", function () {
        c.checked = !c.checked;
        v.cb.setChecked(c.checked);
        paintCard(v, c.checked);
        if (ui.sOn.checked || ui.sOff.checked) refreshList(); else updateCount();
    });
    return v;
}

var buildGen = 0;
function later(fn, ms) {
    // AutoJs 的 ui.post 一定在畫面執行緒執行；沒有時退回 setTimeout
    try { if (ui.post) { ui.post(fn, ms || 0); return; } } catch (e) { }
    setTimeout(fn, ms || 0);
}
function refreshList() {
    var arr = [];
    for (var i = 0; i < allCards.length; i++) if (visible(allCards[i])) arr.push(allCards[i]);
    var gen = ++buildGen;
    try {
        ui.cardBox.removeAllViews();
    } catch (e) {
        L("清除卡片列表失敗：" + e);
    }
    updateCount();
    var r = 0, logged = false;
    function step() {
        if (gen !== buildGen) return;               // 篩選條件已改變，放棄這次建立
        if (!logged) { logged = true; L("開始顯示 " + arr.length + " 張卡片"); }
        try {
            for (var n = 0; n < 5 && r < arr.length; n++, r += COLS) {
                var row = ui.inflate('<horizontal w="*" gravity="left"/>', ui.cardBox, false);
                for (var k = 0; k < COLS; k++) {
                    if (r + k < arr.length) row.addView(makeCardView(arr[r + k], row));
                    // 最後一列不足 4 張時不用補空格（卡片是固定寬度）
                }
                ui.cardBox.addView(row);
            }
        } catch (e) {
            L("顯示卡片時發生錯誤（第 " + r + " 張）：" + e);
            toast("顯示卡片時發生錯誤：" + e);
            return;
        }
        if (r < arr.length) later(step, 30);
        else {
            var cnt = -1;
            try { cnt = ui.cardBox.getChildCount(); } catch (e) { }
            L("卡片顯示完成：" + arr.length + " 張，" + cnt + " 列（每張寬 " + CARD_W + "dp）");
        }
    }
    later(step, 0);
}

function updateCount() {
    var n = 0, s = 0, a = 0;
    for (var i = 0; i < allCards.length; i++) {
        if (!allCards[i].checked) continue;
        n++;
        if (allCards[i].rank === "S") s++;
        if (allCards[i].rank === "A") a++;
    }
    ui.countText.setText("已選 " + n + " / " + allCards.length + " 張（S:" + s + "張 A:" + a + "張）");
}

function saveSelection() {
    var sel = [];
    for (var i = 0; i < allCards.length; i++) if (allCards[i].checked) sel.push(allCards[i].name);
    store.put("selected", sel);
    store.put("startFirst", ui.startFirst.checked);
    store.put("sellWhenFull", ui.sellWhenFull.checked);
    return sel;
}

ui.search.addTextChangedListener(new android.text.TextWatcher({
    beforeTextChanged: function () {},
    onTextChanged: function () {},
    afterTextChanged: function () { refreshList(); }
}));
[ui.eAll, ui.eFire, ui.eWater, ui.eThunder, ui.sAll, ui.sOn, ui.sOff].forEach(function (r) {
    r.on("check", function (checked) { if (checked) setTimeout(refreshList, 30); });
});
ui.selAll.on("click", function () { setVisibleChecked(true); });
ui.selNone.on("click", function () { setVisibleChecked(false); });
function setVisibleChecked(v) {
    var targets = [];
    for (var i = 0; i < allCards.length; i++) if (visible(allCards[i])) targets.push(allCards[i]);
    for (var j = 0; j < targets.length; j++) targets[j].checked = v;
    refreshList();
}
L("載入 " + allCards.length + " 張卡片");
refreshList();

// ------------------------------------------------------------------ 懸浮控制窗
var fw = null;
var stopRequested = false;
var running = false;
var captureReady = false;
/** 常駐懸浮控制窗：在遊戲畫面上直接按「領取／販售／停止」，☰ 回到設定畫面 */
function hasFloatyPerm() {
    try { return floaty.checkPermission(); } catch (e) { return true; }
}
/** floaty.window 裡的元件是非同步掛上的：剛建立時 fw.st 等都是 undefined，要等它們出現再設定 */
function initFloaty(w, tries) {
    if (w !== fw) return;                          // 視窗已關閉或重建
    if (!w.st || !w.go || !w.sell || !w.stop || !w.home || w.getX() < 0) {
        if (tries > 100) { toast("懸浮窗初始化逾時"); return; }
        setTimeout(function () { initFloaty(w, tries + 1); }, 50);
        return;
    }
    try {
        // 起始位置：右側中間（不蓋住設定畫面上方的選項）
        var dm = context.getResources().getDisplayMetrics();
        w.setPosition(Math.max(0, dm.widthPixels - Math.round(175 * dm.density)), Math.round(dm.heightPixels * 0.45));
        // 按住狀態文字可拖曳移動
        var ME = android.view.MotionEvent;
        var dx = 0, dy = 0, wx = 0, wy = 0, oldText = "", inZone = false;
        var zoneY = dm.heightPixels - Math.round(90 * dm.density);   // 手指拖到這條線以下放開就關閉
        function setZone(z) {
            if (z === inZone) return;
            inZone = z;
            w.box.setBackgroundColor(colors.parseColor(z ? "#ddc62828" : "#cc000000"));
            w.st.setText(z ? "放開即可關閉懸浮窗" : "拖到螢幕最底下放開可關閉");
        }
        w.st.setOnTouchListener(new android.view.View.OnTouchListener({
            onTouch: function (v, ev) {
                var act = ev.getActionMasked();
                if (act === ME.ACTION_DOWN) {
                    dx = ev.getRawX(); dy = ev.getRawY(); wx = w.getX(); wy = w.getY();
                    oldText = String(w.st.getText());
                    inZone = true; setZone(false);
                } else if (act === ME.ACTION_MOVE) {
                    w.setPosition(Math.round(wx + ev.getRawX() - dx), Math.round(wy + ev.getRawY() - dy));
                    setZone(ev.getRawY() >= zoneY);
                } else if (act === ME.ACTION_UP || act === ME.ACTION_CANCEL) {
                    if (act === ME.ACTION_UP && ev.getRawY() >= zoneY) {
                        if (running) { stopRequested = true; L("懸浮窗已關閉，停止目前的工作"); }
                        toast("懸浮窗已關閉，回到本 App 會再出現");
                        closeFloaty();
                        return true;
                    }
                    setZone(false);
                    w.st.setText(oldText);
                    if (w.getY() + w.getHeight() > dm.heightPixels) w.setPosition(w.getX(), dm.heightPixels - w.getHeight());
                }
                return true;
            }
        }));
        w.go.on("click", function () { startJob("gift", true); });
        w.sell.on("click", function () { startJob("sell", true); });
        w.stop.on("click", function () {
            if (!running) { toast("目前沒有在執行"); return; }
            stopRequested = true;
            w.st.setText("停止中…（完成目前動作後停止）");
        });
        // 長按「停止」：只讀取目前頁數（不點擊遊戲），用來檢查文字辨識是否正常
        w.stop.setOnLongClickListener(new android.view.View.OnLongClickListener({
            onLongClick: function () {
                if (!running) launch("pagetest", [], true);
                return true;                       // 吃掉這次按壓，不再觸發「停止」
            }
        }));
        w.home.on("click", function () {
            try { app.launchPackage(context.getPackageName()); } catch (e) {}
        });
    } catch (e) {
        toast("懸浮窗設定失敗：" + e);
    }
}

function showFloaty() {
    if (!hasFloatyPerm()) {
        toast("請允許「顯示在其他應用程式上層」（懸浮窗）權限，再回到本 App");
        try { floaty.requestPermission(); } catch (e) {}
        return false;
    }
    ui.run(function () {
        if (fw) return;
        try {
            fw = floaty.window(
                '<frame id="box" bg="#cc000000" padding="6">' +
                '  <vertical>' +
                '    <text id="st" text="待命中（按住這裡可拖曳）" textColor="#ffffff" textSize="11sp" w="150" maxLines="3"/>' +
                '    <horizontal>' +
                '      <button id="go" text="▶領取" textSize="11sp" w="75" h="38"/>' +
                '      <button id="sell" text="💰販售" textSize="11sp" w="75" h="38"/>' +
                '    </horizontal>' +
                '    <horizontal>' +
                '      <button id="stop" text="■停止" textSize="11sp" w="75" h="38"/>' +
                '      <button id="home" text="☰設定" textSize="11sp" w="75" h="38"/>' +
                '    </horizontal>' +
                '  </vertical>' +
                '</frame>');
            initFloaty(fw, 0);
        } catch (e) {
            fw = null;
            toast("懸浮窗無法顯示：" + e);
        }
    });
    return true;
}
function setFloatyStatus(msg) {
    if (!fw) return;
    ui.run(function () { if (fw && fw.st) fw.st.setText(msg); });
}
function closeFloaty() {
    ui.run(function () { if (fw) { try { fw.close(); } catch (e) {} fw = null; } });
}

// ------------------------------------------------------------------ 影像工具
var screenW = 1080, screenH = 1920, S = 1;      // S = 實際寬 / 1080
var tplCache = {};

function shot() {
    var img = captureScreen();
    screenW = img.getWidth();
    screenH = img.getHeight();
    S = screenW / 1080;
    return img;
}
function copyImg(img) { return images.clip(img, 0, 0, img.getWidth(), img.getHeight()); }
function px(x, y) { return [x * screenW / 1080, y * screenH / 1920]; }

function tpl(name) {
    var key = name + "@" + screenW;
    if (tplCache[key]) return tplCache[key];
    var p = files.join(ASSET, name + ".png");
    if (!files.exists(p)) return null;
    var raw = images.read(p);
    var k = screenW / 720;
    var t = Math.abs(k - 1) > 0.01 ? images.scale(raw, k, k) : raw;
    if (t !== raw) raw.recycle();
    tplCache[key] = t;
    return t;
}

function find(img, name, threshold, region) {
    var t = tpl(name);
    if (!t) return null;
    var opt = { threshold: threshold || CFG.matchThreshold };
    if (region) opt.region = region;
    var p = images.findImage(img, t, opt);
    if (!p) return null;
    return { x: p.x + t.getWidth() / 2, y: p.y + t.getHeight() / 2 };
}

function findAll(img, name, threshold) {
    var t = tpl(name);
    if (!t) return [];
    var res = images.matchTemplate(img, t, { threshold: threshold || CFG.matchThreshold, max: 12 });
    var out = [];
    var ms = res.matches;
    for (var i = 0; i < ms.length; i++) {
        var x = ms[i].point.x + t.getWidth() / 2, y = ms[i].point.y + t.getHeight() / 2;
        var dup = false;
        for (var j = 0; j < out.length; j++) if (Math.abs(out[j].x - x) < 20 && Math.abs(out[j].y - y) < 20) dup = true;
        if (!dup) out.push({ x: x, y: y });
    }
    out.sort(function (a, b) { return a.y - b.y; });
    return out;
}

/** 兩張圖同一區域（1080 基準）的相似度，1 = 完全相同 */
function regionSim(a, b, x1, y1, x2, y2) {
    var X = Math.round(x1 * S), Y = Math.round(y1 * screenH / 1920);
    var Wd = Math.round((x2 - x1) * S), Hd = Math.round((y2 - y1) * screenH / 1920);
    var ca = images.clip(a, X, Y, Wd, Hd), cb = images.clip(b, X, Y, Wd, Hd);
    var r = images.matchTemplate(cb, ca, { threshold: 0, max: 1 });
    var sim = r.matches.length ? r.matches[0].similarity : 0;
    ca.recycle(); cb.recycle();
    return sim;
}

/** 以 1080 基準座標中心點附近取樣，判斷是紅色（選取）還是綠色（未選取）按鈕 */
function isRed(img, cx, cy) {
    var red = 0, green = 0;
    for (var dx = -60; dx <= 60; dx += 15) {
        for (var dy = -24; dy <= 24; dy += 8) {
            var p = px(cx + dx, cy + dy);
            var c = images.pixel(img, Math.round(p[0]), Math.round(p[1]));
            var r = colors.red(c), g = colors.green(c), b = colors.blue(c);
            if (r > 140 && r > g + 60 && r > b + 40) red++;
            else if (g > 110 && g > r + 30) green++;
        }
    }
    return red > green;
}

/** 區域（1080 基準）取樣：回傳 { std: 各色彩標準差最大值, mean: 平均亮度 } */
function colorStats(img, x1, y1, x2, y2, step) {
    step = step || 8;
    var n = 0, s = [0, 0, 0], ss = [0, 0, 0];
    for (var y = y1; y < y2; y += step) {
        for (var x = x1; x < x2; x += step) {
            var p = px(x, y);
            var c = images.pixel(img, Math.round(p[0]), Math.round(p[1]));
            var v = [colors.red(c), colors.green(c), colors.blue(c)];
            for (var k = 0; k < 3; k++) { s[k] += v[k]; ss[k] += v[k] * v[k]; }
            n++;
        }
    }
    var std = 0, mean = 0;
    for (var k2 = 0; k2 < 3; k2++) {
        var m = s[k2] / n;
        std = Math.max(std, Math.sqrt(Math.max(0, ss[k2] / n - m * m)));
        mean += m / 3;
    }
    return { std: std, mean: mean };
}

/** 清單最下面那段只剩底圖 = 這頁已經看到底了 */
function giftListAtBottom(img) {
    var st = colorStats(img, 60, POS.giftBottomY[0], 1020, POS.giftBottomY[1], 12);
    return st.std < CFG.bottomStd && st.mean > 15;
}

/** 名稱比對：完全包含，或等長視窗模糊比對（容許 OCR 錯一兩個字） */
function normName(t) { return String(t || "").replace(/[\s　・·.,，。:：'"「」『』()（）\-—_]/g, ""); }
function similarity(a, b) {
    // 以最長共同子序列近似 difflib 的 ratio
    var n = a.length, m = b.length;
    if (!n && !m) return 1;
    var dp = [];
    for (var i = 0; i <= n; i++) { dp.push([]); for (var j = 0; j <= m; j++) dp[i].push(0); }
    for (var i2 = 1; i2 <= n; i2++)
        for (var j2 = 1; j2 <= m; j2++)
            dp[i2][j2] = a[i2 - 1] === b[j2 - 1] ? dp[i2 - 1][j2 - 1] + 1 : Math.max(dp[i2 - 1][j2], dp[i2][j2 - 1]);
    return 2 * dp[n][m] / (n + m);
}
function nameMatch(target, text) {
    var t = normName(target), s = normName(text);
    if (!t) return true;
    if (s.indexOf(t) >= 0) return true;
    for (var i = 0; i < Math.max(1, s.length - t.length + 1); i++) {
        if (similarity(t, s.substr(i, t.length)) >= CFG.nameMatchRatio) return true;
    }
    return false;
}

// 文字辨識引擎：AutoJs6 6.8 的 MLKit OCR 走外掛（需 AutoJs6 的簽章權限），
// 打包後的 APK 連不到外掛，所以 APK 內改用一起打包的 Rapid / Paddle OCR。
var IS_PACKAGED = (function () {
    try { return String(context.getPackageName()) !== "org.autojs.autojs6"; } catch (e) { return false; }
})();
var ocrEngines = null, ocrEngineIdx = 0, ocrEngineLogged = false;
function buildOcrEngines() {
    var list = [];
    if (typeof ocr === "undefined") return list;
    // 打包成 APK 後 OCR 不能用，硬呼叫內建引擎會讓 App 直接閃退（原生程式庫崩潰），所以完全不用
    if (IS_PACKAGED) { L("APK 版不使用文字辨識，改用圖片比對"); return list; }
    function add(name, fn) { list.push({ name: name, fn: fn }); }
    var embedded = [];
    try { if (ocr.rapid) embedded.push(["rapid", function (i) { return ocr.rapid.recognizeText(i); }]); } catch (e) {}
    try { if (ocr.paddle) embedded.push(["paddle", function (i) { return ocr.paddle.recognizeText(i); }]); } catch (e) {}
    var plugin = [["default", function (i) { return ocr.recognizeText(i); }]];
    try { if (ocr.mlkit) plugin.push(["mlkit", function (i) { return ocr.mlkit.recognizeText(i); }]); } catch (e) {}
    var order = IS_PACKAGED ? embedded.concat(plugin) : plugin.concat(embedded);
    for (var k = 0; k < order.length; k++) add(order[k][0], order[k][1]);
    return list;
}
function joinOcr(r) {
    if (r == null) return "";
    if (typeof r === "string") return r;
    var out = [];
    var n = r.length !== undefined ? r.length : (r.size ? r.size() : 0);
    for (var i = 0; i < n; i++) {
        var it = r.length !== undefined ? r[i] : r.get(i);
        out.push(it && it.label !== undefined ? String(it.label) : String(it));
    }
    return out.join("");
}
/** 辨識圖片文字；引擎丟例外就換下一個。全部失敗時丟出最後一個例外 */
function ocrRecognize(c) {
    if (ocrEngines === null) ocrEngines = buildOcrEngines();
    var lastErr = null;
    while (ocrEngineIdx < ocrEngines.length) {
        var eng = ocrEngines[ocrEngineIdx];
        try {
            var txt = joinOcr(eng.fn(c));
            if (!ocrEngineLogged) { ocrEngineLogged = true; L("文字辨識引擎：" + eng.name); }
            return txt;
        } catch (e) {
            lastErr = e;
            L("文字辨識引擎 " + eng.name + " 無法使用：" + e);
            ocrEngineIdx++;
        }
    }
    throw lastErr || new Error("沒有可用的文字辨識引擎");
}

var ocrOk = null;
function ocrText(img, x1, y1, x2, y2) {
    if (ocrOk === false) return "";
    try {
        var X = Math.max(0, Math.round(x1)), Y = Math.max(0, Math.round(y1));
        var c = images.clip(img, X, Y, Math.round(x2) - X, Math.round(y2) - Y);
        var txt;
        try { txt = ocrRecognize(c); } finally { c.recycle(); }
        ocrOk = true;
        return txt;
    } catch (e) {
        if (ocrOk === null) L("文字辨識無法使用，只用圖示比對（" + e + "）");
        ocrOk = false;
        return "";
    }
}

/** 讀「領取」鈕那一列的卡名 */
function nameOf(img, by) {
    var b = POS.nameBox;
    return ocrText(img, b[0] * S, by + b[1] * S, b[2] * S, by + b[3] * S);
}

function tapP(p) { press(p.x + random(-4, 4), p.y + random(-4, 4), 120); }
function tapXY(x, y) { var p = px(x, y); press(p[0] + random(-3, 3), p[1] + random(-3, 3), 120); }

function waitFind(name, timeout) {
    var end = Date.now() + (timeout || 5000);
    while (Date.now() < end) {
        var p = find(shot(), name);
        if (p) return p;
        sleep(300);
    }
    return null;
}
function waitTapAny(names, timeout) {
    var end = Date.now() + (timeout || 8000);
    while (Date.now() < end) {
        var img = shot();
        for (var i = 0; i < names.length; i++) {
            var p = find(img, names[i]);
            if (p) { tapP(p); return names[i]; }
        }
        sleep(400);
    }
    return null;
}

// ------------------------------------------------------------------ 卡片圖示比對
function prepareIcons(names) {
    var out = [];
    for (var i = 0; i < allCards.length; i++) {
        var c = allCards[i];
        if (names.indexOf(c.name) < 0) continue;
        var raw = images.read(c.path);
        if (!raw) { L("無法讀取圖示：" + c.name); continue; }
        var variants = [];
        var ks = [0.95, 1.0, 1.05];
        var cr = POS.iconCrop;
        for (var j = 0; j < ks.length; j++) {
            var size = Math.round(POS.iconSize * S * ks[j]);
            var full = images.resize(raw, [size, size], "CUBIC");
            var cx = Math.round(cr[0] * size), cy = Math.round(cr[1] * size);
            variants.push(images.clip(full, cx, cy, Math.round(cr[2] * size) - cx, Math.round(cr[3] * size) - cy));
            full.recycle();
        }
        raw.recycle();
        out.push({ name: c.name, icons: variants, got: 0 });
    }
    return out;
}

function iconScore(img, by, target) {
    var a = POS.iconArea;
    var x = Math.round(a[0] * S), y = Math.round(by + a[1] * S);
    var w = Math.round((a[2] - a[0]) * S), h = Math.round((a[3] - a[1]) * S);
    if (y < 0) { h += y; y = 0; }
    if (y + h > img.getHeight()) h = img.getHeight() - y;
    if (h < POS.iconSize * S * 0.6) return 0;
    var area = images.clip(img, x, y, w, h);
    var best = 0;
    for (var i = 0; i < target.icons.length; i++) {
        var t = target.icons[i];
        if (t.getWidth() >= area.getWidth() || t.getHeight() >= area.getHeight()) continue;
        var r = images.matchTemplate(area, t, { threshold: 0.3, max: 1 });
        if (r.matches.length && r.matches[0].similarity > best) best = r.matches[0].similarity;
    }
    area.recycle();
    return best;
}

// ------------------------------------------------------------------ 禮物盒
function setFilterSpirit() {
    if (find(shot(), "gift_filter_spirit")) { L("篩選已是「精靈」"); return true; }
    L("設定篩選：全部OFF → 精靈");
    tapXY(POS.filterBtn[0], POS.filterBtn[1]);
    if (!waitFind("gift_dialog", 6000)) { L("篩選視窗沒有出現"); return false; }
    sleep(500);
    var ok = false;
    for (var i = 0; i < 4 && !ok; i++) {
        var img = shot();
        var off = find(img, "gift_all_off");
        if (off) {
            tapP(off); sleep(800);
            if (find(shot(), "gift_all_on")) ok = true;
            continue;
        }
        var on = find(img, "gift_all_on");
        if (on) { tapP(on); sleep(800); continue; }
        sleep(500);
    }
    if (!ok) { L("無法將篩選全部關閉"); return false; }
    for (var j = 0; j < 2; j++) {
        tapXY(POS.spirit[0], POS.spirit[1]);
        sleep(800);
        if (isRed(shot(), POS.spirit[0], POS.spirit[1])) break;
        if (j === 1) { L("「精靈」沒有被選取"); return false; }
    }
    if (!waitTapAny(["gift_dialog_ok"], 3000)) { L("找不到篩選視窗的 OK"); return false; }
    sleep(1500);
    return true;
}

// 頁數「123/456」用數字樣板比對（OpenCV），不依賴 OCR；樣板是 1080 寬截圖切出來的
var pageDigitTpl = null, pageDigitW = 0;
function loadPageDigits() {
    if (pageDigitTpl && pageDigitW === screenW) return pageDigitTpl;
    if (pageDigitTpl) for (var i0 = 0; i0 < pageDigitTpl.length; i0++) pageDigitTpl[i0].img.recycle();
    pageDigitTpl = null;
    var names = "0123456789".split("").concat(["slash"]), out = [];
    var k = screenW / 1080;
    for (var i = 0; i < names.length; i++) {
        var p = files.join(ASSET, "page_digit_" + names[i] + ".png");
        if (!files.exists(p)) return null;
        var raw = images.read(p);
        if (!raw) return null;
        var t = Math.abs(k - 1) > 0.01 ? images.scale(raw, k, k) : raw;
        if (t !== raw) raw.recycle();
        out.push({ ch: names[i] === "slash" ? "/" : names[i], img: t });
    }
    pageDigitTpl = out;
    pageDigitW = screenW;
    return out;
}
/** 在頁數區塊裡找每個數字／斜線，依 x 排好回傳字串（例如 "265/399"），找不到回傳 "" */
function readPageDigits(c) {
    var tp = loadPageDigits();
    if (!tp) return "";
    var cands = [];
    for (var i = 0; i < tp.length; i++) {
        var t = tp[i].img;
        if (t.getWidth() >= c.getWidth() || t.getHeight() >= c.getHeight()) continue;
        var r = images.matchTemplate(c, t, { threshold: 0.8, max: 12 });
        for (var j = 0; j < r.matches.length; j++) {
            var m = r.matches[j];
            cands.push({ s: m.similarity, x: m.point.x + t.getWidth() / 2, ch: tp[i].ch });
        }
    }
    cands.sort(function (a, b) { return b.s - a.s; });
    var keep = [], gap = 13 * screenW / 1080;
    for (var k = 0; k < cands.length; k++) {
        var ok = true;
        for (var q = 0; q < keep.length; q++) if (Math.abs(keep[q].x - cands[k].x) < gap) { ok = false; break; }
        if (ok) keep.push(cands[k]);
    }
    keep.sort(function (a, b) { return a.x - b.x; });
    var s = "";
    for (var n = 0; n < keep.length; n++) s += keep[n].ch;
    return s;
}

function readPageNumber() {
    try {
        var img = shot();
        var a = px(380, 1545), b = px(700, 1615);
        var c = images.clip(img, Math.round(a[0]), Math.round(a[1]), Math.round(b[0] - a[0]), Math.round(b[1] - a[1]));
        var txt = "";
        try {
            txt = readPageDigits(c);
            if (!/\d+\/\d+/.test(txt)) {
                // 樣板讀不到才用 OCR（APK 內可能沒有可用的 OCR）
                var t2 = "";
                if (typeof ocr !== "undefined") {
                    try { t2 = ocrRecognize(c); } catch (e2) { L("頁數 OCR 失敗：" + e2); }
                }
                txt = "樣板「" + txt + "」 OCR「" + t2 + "」";
                if (/\d+\s*[\/／\|]+\s*\d+/.test(t2)) txt = t2;
            }
        } finally { c.recycle(); }
        // 斜線可能被讀成「//」「／」「|」等
        var m = /(\d+)\s*[\/／\\|]+\s*(\d+)/.exec(txt);
        if (!m) { L("頁數辨識讀到「" + txt + "」，看不出頁數"); return null; }
        var cur = m[1], total = parseInt(m[2], 10);
        // 斜線有時被讀成「1」（211/456 → 2111/456）：超過總頁數就去掉最後一位
        while (cur && parseInt(cur, 10) > total) cur = cur.slice(0, -1);
        return cur && parseInt(cur, 10) >= 1 ? parseInt(cur, 10) : null;
    } catch (e) {
        L("頁數辨識失敗：" + e);
        return null;
    }
}

/** 讀分頁滾輪中間那排三位數，讀不到回傳 null */
function readDrum() {
    var img = shot();
    var a = px(360, 845), b = px(730, 935);
    var d = ocrText(img, a[0], a[1], b[0], b[1]).replace(/\D/g, "");
    return d.length === 3 ? d : null;
}

function setDrum(cur, target) {
    for (var i = 0; i < 3; i++) {
        var delta = (parseInt(target[i], 10) - parseInt(cur[i], 10) + 10) % 10;
        if (delta === 0) continue;
        var up = delta <= 5;
        var n = up ? delta : 10 - delta;
        for (var k = 0; k < n; k++) {
            tapXY(POS.drumX[i], up ? POS.drumUp : POS.drumDown);
            sleep(CFG.drumDelay);
        }
    }
}

/** 用分頁滾輪跳到指定頁；跳完讀頁數確認，不對就重設（最多 3 次），都失敗才逐頁翻 */
function gotoGiftPage(page) {
    var first = find(shot(), "gift_first_page");
    if (first) { tapP(first); sleep(CFG.pageDelay); }
    if (page <= 1) return;
    var remaining = page - 1;
    if (page <= 999) {
        var target = ("00" + page).slice(-3), now = 1, okJump = false;
        for (var attempt = 0; attempt < 3 && !stopRequested; attempt++) {
            tapXY(POS.pageCounter[0], POS.pageCounter[1]);
            if (!waitFind("page_dialog", 4000)) break;
            sleep(500);
            var cur = readDrum() || ("00" + now).slice(-3);
            for (var r = 0; r < 3; r++) {
                setDrum(cur, target);
                sleep(600);
                var seen = readDrum();
                if (seen === null || seen === target) break;
                L("滾輪顯示 " + seen + "，目標 " + target + "，修正中");
                cur = seen;
            }
            waitTapAny(["page_ok"], 3000);
            sleep(CFG.pageDelay);
            var actual = readPageNumber();
            if (actual === null || actual === page) {
                L("跳到第 " + page + " 頁" + (actual ? "" : "（無法讀頁數確認）"));
                okJump = true;
                break;
            }
            L("目標第 " + page + " 頁，實際到了第 " + actual + " 頁，重新設定（" + (attempt + 1) + "/3）");
            now = actual;
        }
        if (okJump) return;
        L("滾輪跳頁失敗，改用逐頁翻");
        var cp = readPageNumber() || 1;
        if (cp > page) {
            var f2 = find(shot(), "gift_first_page");
            if (f2) { tapP(f2); sleep(CFG.pageDelay); }
            cp = 1;
        }
        remaining = page - cp;
    }
    for (var j = 0; j < remaining && !stopRequested; j++) {
        var nxt = find(shot(), "gift_next_page");
        if (!nxt) break;
        tapP(nxt);
        sleep(800);
    }
}

/** 領取後等待清單更新：回傳 "full"／true（已更新）／false（沒變化） */
function waitListUpdate(before, by) {
    var end = Date.now() + CFG.claimTimeout;
    var changed = false, last = null;
    var byBase = by * 1920 / screenH;
    var y1 = byBase - 115, y2 = byBase + 75;       // 該列（1080x1920 基準）
    while (Date.now() < end) {
        sleep(500);
        var cur = copyImg(shot());
        if (find(cur, "gift_full")) { cur.recycle(); if (last) last.recycle(); return "full"; }
        if (!changed) {
            // 該列變了，或整個清單有位移（同一張卡補上來時該列看起來一樣，但下方各列會往上移）
            if (regionSim(before, cur, 0, y1, 1080, y2) < 0.95 ||
                regionSim(before, cur, POS.textX[0], POS.listArea[0], POS.textX[1], POS.listArea[1]) < 0.97) {
                changed = true; last = cur;
            }
            else cur.recycle();
            continue;
        }
        var sim = regionSim(last, cur, POS.textX[0], POS.listArea[0], POS.textX[1], POS.listArea[1]);
        last.recycle();
        last = cur;
        if (sim > 0.985) { last.recycle(); sleep(300); return true; }
    }
    if (last) last.recycle();
    return changed;
}

/** 拖曳約 2 列後在終點停住再放開，避免慣性滑過頭；有移動回傳 true */
function scrollList(before) {
    var x = 540 * S;
    var yHi = (1050 + CFG.scrollPx / 2) * screenH / 1920;
    var yLo = (1050 - CFG.scrollPx / 2) * screenH / 1920;
    // 路徑：等速拖曳（切成多段）＋ 在終點原地停住數段；每段時間相同
    var seg = 100, pts = [];
    var nMove = Math.max(2, Math.round(CFG.scrollMs / seg));
    var nHold = Math.max(1, Math.round(CFG.scrollHoldMs / seg));
    for (var i = 0; i <= nMove; i++) pts.push([x, yHi + (yLo - yHi) * i / nMove]);
    for (var j = 0; j < nHold; j++) pts.push([x, yLo]);
    gesture.apply(null, [seg * (pts.length - 1)].concat(pts));
    sleep(1000);
    var after = shot();
    var moved = regionSim(before, after, POS.textX[0], POS.listArea[0], POS.textX[1], POS.listArea[1]) < 0.97;
    return moved;
}

/** 背包滿的處理：按「否」，依設定販賣後回原頁；回傳 true 表示可以繼續領取 */
function handleFull(page) {
    waitTapAny(["gift_full_no"], 3000);
    sleep(1000);
    if (!store.get("sellWhenFull", false)) { L("未啟用「背包滿時自動販賣」，停止領取"); return false; }
    return sellAndReturn(page);
}

function runGift(names) {
    shot();                                        // 先取得解析度，圖示才能正確縮放
    var targets = prepareIcons(names);
    if (!targets.length) { L("沒有勾選卡片"); return; }
    L("開始領取 " + targets.length + " 種卡片");
    if (!setFilterSpirit()) return;
    var page = 1;
    if (store.get("startFirst", true)) {
        var first = find(shot(), "gift_first_page");
        if (first) { L("從第 1 頁開始領取"); tapP(first); sleep(1500); }
    } else {
        var cur = readPageNumber();
        if (cur) { page = cur; L("從目前頁數（第 " + page + " 頁）開始領取"); }
        else L("無法讀取目前頁數，從目前畫面開始；背包滿販賣後將從第 1 頁重新找");
    }
    var scrolls = 0, total = 0, unsure = 0, sameStreak = 0, pageStuck = 0, lastHit = null;
    while (!stopRequested) {
        var screen = copyImg(shot());
        // 「持有卡片已達上限」視窗有時在清單更新完之後才跳出來，所以每次截圖都要檢查
        if (find(screen, "gift_full")) {
            screen.recycle();
            if (lastHit) { lastHit.got = Math.max(0, lastHit.got - 1); total = Math.max(0, total - 1); lastHit = null; }
            L("持有卡片數量已達上限，按「否」");
            if (!handleFull(page)) break;
            scrolls = 0;
            continue;
        }
        lastHit = null;
        var limitY = POS.btnMaxY * screenH / 1920;
        var buttons = findAll(screen, "gift_receive");
        var claimed = false, full = false;
        for (var b = 0; b < buttons.length && !claimed && !full && !stopRequested; b++) {
            var btn = buttons[b];
            if (btn.y >= limitY) continue;
            // 取分數最高的目標，避免先比到的別張卡剛好過門檻就被誤領
            var bestSc = 0, bestT = null;
            for (var t = 0; t < targets.length; t++) {
                var sc = iconScore(screen, btn.y, targets[t]);
                if (sc > bestSc) { bestSc = sc; bestT = targets[t]; }
            }
            if (!bestT || bestSc < CFG.textConfirmMin) continue;
            var hit = null, label = "";
            if (bestSc >= CFG.iconThreshold) { hit = bestT; label = bestT.name + " " + bestSc.toFixed(2); }
            else {
                // 分數差一點：用文字辨識讀卡名確認（長得像的別張卡名稱不同，不會誤領）
                var nm = nameOf(screen, btn.y);
                if (nm) {
                    for (var t2 = 0; t2 < targets.length && !hit; t2++)
                        if (nameMatch(targets[t2].name, nm)) { hit = targets[t2]; label = hit.name + " " + bestSc.toFixed(2) + "+文字"; }
                    if (!hit) L("圖示疑似「" + bestT.name + "」(" + bestSc.toFixed(2) + ")，但名稱讀到「" + nm + "」，不領");
                }
            }
            if (!hit) continue;
            L("領取 " + label + "（p" + page + "）");
            tapP(btn);
            var res = waitListUpdate(screen, btn.y);
            if (res === "full") { full = true; break; }
            if (!res) {
                // 相同的卡連續排在一起時，領完第一張後第二張補到同一位置，畫面看起來沒變
                sameStreak++;
                if (sameStreak > CFG.sameRetry) {
                    L("連續 " + sameStreak + " 次點擊後畫面都沒變化，可能是點擊無效或連線問題，停止");
                    stopRequested = true;
                    break;
                }
                L("畫面沒變（可能是相同的卡補上來），重新確認（" + sameStreak + "/" + CFG.sameRetry + "）");
                unsure++;
            } else sameStreak = 0;
            hit.got++;
            total++;
            lastHit = hit;
            claimed = true;
        }
        if (full) {
            screen.recycle();
            L("持有卡片數量已達上限，按「否」");
            if (!handleFull(page)) break;
            scrolls = 0;
            continue;
        }
        if (stopRequested) { screen.recycle(); break; }
        if (claimed) { screen.recycle(); continue; }
        // 這一畫面沒有目標 → 清單下方已空白就換頁，否則往下捲動
        if (giftListAtBottom(screen)) {
            // 這頁看完了
        } else if (scrolls < CFG.maxScrollsPerPage && scrollList(screen)) { scrolls++; screen.recycle(); continue; }
        var nxt = find(screen, "gift_next_page");
        if (!nxt) { screen.recycle(); L("已到最後一頁"); break; }
        tapP(nxt);
        page++;
        scrolls = 0;
        L("── 第 " + page + " 頁 ──");
        sleep(CFG.pageDelay);
        // 確認真的換頁了：頁數和清單都跟換頁前一樣，代表遊戲沒反應
        var after = shot();
        if (find(after, "gift_full")) { page--; screen.recycle(); continue; }
        if (regionSim(screen, after, 380, 1545, 700, 1615) > 0.99 &&
            regionSim(screen, after, POS.textX[0], POS.listArea[0], POS.textX[1], POS.listArea[1]) > 0.99) {
            pageStuck++;
            L("按了下一頁但畫面沒有變化（" + pageStuck + "/3）");
            if (pageStuck >= 3) {
                page -= pageStuck;
                L("連續 3 次換頁都沒反應，遊戲可能卡住或斷線，停止（實際停在第 " + page + " 頁）");
                screen.recycle();
                break;
            }
        } else pageStuck = 0;
        screen.recycle();
    }
    for (var i = 0; i < targets.length; i++) {
        if (targets[i].got) L(targets[i].name + "：領取 " + targets[i].got + " 張");
        for (var j = 0; j < targets[i].icons.length; j++) targets[i].icons[j].recycle();
    }
    L("════ 結束於禮物盒第 " + page + " 頁（本次共領取 " + total + " 張）════");
    if (unsure) L("其中 " + unsure + " 張是相同卡片接連出現、畫面無法確認的領取，張數可能有誤差");
    L("下次從這裡繼續：停在第 " + page + " 頁，選「目前頁數」");
}

function sellAndReturn(page) {
    L("背包已滿，前往喵蓮社販賣（目前在第 " + page + " 頁）");
    var sold = runSell(0);
    if (sold === 0) { L("沒有賣出任何卡，無法騰出空間，停止領取"); return false; }
    if (!gotoGiftBox()) return false;
    if (!setFilterSpirit()) return false;
    gotoGiftPage(page);
    L("回到禮物盒第 " + page + " 頁，繼續領取");
    return true;
}

function gotoGiftBox() {
    for (var i = 0; i < 25 && !stopRequested; i++) {
        var img = shot(), p;
        if ((p = find(img, "gift_full"))) { var no = find(img, "gift_full_no"); if (no) tapP(no); }
        else if ((p = find(img, "sell_ok"))) tapP(p);
        else if (find(img, "gift_receive") || find(img, "gift_filter_spirit") || find(img, "gift_filter_all")) return true;
        else if ((p = find(img, "menu_gift"))) { L("打開禮物盒"); tapP(p); }
        else if ((p = find(img, "sell_back"))) tapP(p);
        else if ((p = find(img, "sell_menu"))) tapP(p);
        sleep(1500);
    }
    L("回不到禮物盒");
    return false;
}

// ------------------------------------------------------------------ 販售
/** 模板在畫面上的最高相似度（除錯用） */
function bestScore(img, name) {
    try {
        var t = tpl(name);
        if (!t) return "沒有模板";
        var r = images.matchTemplate(img, t, { threshold: 0, max: 1 });
        return r.matches.length ? r.matches[0].similarity.toFixed(2) : "0";
    } catch (e) { return "錯誤 " + e; }
}

function gotoSellList() {
    var inNyan = 0, tappedNyan = false;
    for (var i = 0; i < 25 && !stopRequested; i++) {
        var img = shot(), p;
        var back = find(img, "sell_back", 0.8), tab = find(img, "sell_tab", 0.8);
        var nyan = find(img, "sell_nyan"), shop = find(img, "sell_shop");
        inNyan = back && !nyan && !shop ? inNyan + 1 : 0;
        if ((p = find(img, "sell_ok"))) tapP(p);
        else if ((p = find(img, "sell_no"))) tapP(p);
        else if (tab) {
            L("切換到「販售卡片」分頁");
            tapP(tab);
            sleep(2000);
            return true;
        }
        else if (tappedNyan && inNyan >= 3) {
            // 分頁按鈕可能被懸浮窗擋住：已在喵蓮社就直接點固定位置
            L("找不到「販售卡片」分頁圖案，改點固定位置");
            tapXY(847, 705);
            sleep(2000);
            return true;
        }
        else if (nyan) { L("進入喵蓮社"); tapP(nyan); tappedNyan = true; }
        else if (shop) { L("進入商店"); tapP(shop); }
        else if ((p = find(img, "sell_menu"))) { L("打開 menu"); tapP(p); }
        sleep(1500);
    }
    var last = shot();
    L("走不到販售畫面（返回 " + bestScore(last, "sell_back") + "、販售分頁 " + bestScore(last, "sell_tab") +
      "、喵蓮社 " + bestScore(last, "sell_nyan") + "，畫面 " + screenW + "x" + screenH + "）");
    return false;
}

/** 販售清單最左上角那格是空的（單色底） */
function sellSlotEmpty(img) {
    var h = POS.sellHalf, x = POS.sellFirst[0], y = POS.sellFirst[1];
    return colorStats(img, x - h, y - h, x + h, y + h, 10).std < 25;
}

/** 清單下方頁數是「0 / 0」（只有真的賣完才會這樣；賣卡刷新中仍是 1/4 之類） */
var zeroTpl = null;
function sellCountZero(img) {
    if (zeroTpl === null) {
        var p = files.join(ASSET, "sell_empty_count.png");
        zeroTpl = false;
        if (files.exists(p)) {
            var raw = images.read(p), k = screenW / 1080;          // 這張是 1080 寬截的
            zeroTpl = Math.abs(k - 1) > 0.01 ? images.scale(raw, k, k) : raw;
        }
    }
    if (!zeroTpl) return null;
    var b = POS.sellCountBox, a1 = px(b[0] - 30, b[1] - 20), a2 = px(b[2] + 30, b[3] + 20);
    return !!images.findImage(img, zeroTpl, {
        threshold: 0.85, region: [Math.round(a1[0]), Math.round(a1[1]), Math.round(a2[0] - a1[0]), Math.round(a2[1] - a1[1])]
    });
}

/** 快速販售：一直截圖，哪個按鈕一出現就馬上點；固定賣最左上角那張直到清單清空。maxCount 0 = 全部 */
function runSell(maxCount) {
    maxCount = maxCount || CFG.maxSell;
    L("開始販售（按鈕一出現就點，直到清單清空）");
    if (!gotoSellList()) return 0;
    var sold = 0, lastTap = {}, cardTaps = 0, firstCardTap = Date.now(), emptySince = 0;
    var stage = null, stageSince = Date.now();
    function canTap(n) { return Date.now() - (lastTap[n] || 0) >= CFG.sellRetap; }
    while (!stopRequested && sold < maxCount) {
        var img = shot(), hit = null, names = ["sell_ok", "sell_yes", "sell_btn"];
        for (var i = 0; i < names.length && !hit; i++) {
            var p = find(img, names[i]);
            if (p) hit = { n: names[i], p: p };
        }
        var now = Date.now();
        if (hit) {
            cardTaps = 0;
            if (hit.n !== stage) { stage = hit.n; stageSince = now; }
            else if (hit.n === "sell_yes" && now - stageSince > 6000) {
                L("確認視窗一直沒反應，按取消後重試");
                waitTapAny(["sell_cancel"], 2000);
                stage = null;
                continue;
            } else if (hit.n === "sell_ok" && now - stageSince > 10000) {
                L("「販售成功」視窗關不掉，停止");
                break;
            }
            if (canTap(hit.n)) {
                tapP(hit.p);
                if (hit.n === "sell_ok" && (lastTap.sell_ok || 0) < (lastTap.sell_yes || 0)) {
                    sold++;
                    L("✔ 販售成功（共 " + sold + " 張）");
                }
                lastTap[hit.n] = now;
            }
        } else {
            stage = null;
            if (sellSlotEmpty(img)) {
                emptySince = emptySince || now;
                // 賣完一張後清單會短暫空白刷新：要看到「0 / 0」才算真的空了
                if ((sellCountZero(img) && now - emptySince >= 300) || now - emptySince >= CFG.sellEmptyWait) {
                    L("販售清單已經是空的");
                    break;
                }
                sleep(CFG.sellPoll);
                continue;
            }
            emptySince = 0;
            if (canTap("card")) {
                if (cardTaps >= 3 && now - firstCardTap >= CFG.sellEmptyAfter) {
                    L("點最左上角沒有出現「販賣」鈕，販售清單已清空");
                    break;
                }
                tapXY(POS.sellFirst[0], POS.sellFirst[1]);
                if (cardTaps === 0) firstCardTap = now;
                lastTap.card = now;
                cardTaps++;
            }
        }
        sleep(CFG.sellPoll);
    }
    L("販售結束：共賣出 " + sold + " 張");
    return sold;
}

// ------------------------------------------------------------------ 執行
var sellArmedAt = 0;
function startJob(kind, fromFloaty) {
    if (running) { toast("已經在執行中"); return; }
    var names = saveSelection();
    if (kind === "gift" && !names.length) { toast("請先在設定畫面勾選要領取的卡片"); return; }
    if (kind === "sell") {
        if (fromFloaty) {
            // 懸浮窗上沒辦法跳確認視窗：3 秒內再按一次才開始
            if (Date.now() - sellArmedAt > 3000) {
                sellArmedAt = Date.now();
                setFloatyStatus("會把販售清單全部賣光，3 秒內再按一次「販售」確認");
                return;
            }
            sellArmedAt = 0;
            launch(kind, names, true);
            return;
        }
        confirm("確認販售", "將把喵蓮社「販售卡片」清單裡的卡全部賣光（無法復原），確定要開始嗎？")
            .then(function (ok) { if (ok) launch(kind, names, false); });
        return;
    }
    launch(kind, names, fromFloaty);
}

function launch(kind, names, fromFloaty) {
    running = true;
    stopRequested = false;
    showFloaty();
    threads.start(function () {
        try {
            if (!auto.service) {
                L("請開啟本 App 的「無障礙服務」（點擊用），開啟後會自動開始");
                setFloatyStatus("等待開啟無障礙服務…");
                toast("請開啟本 App 的無障礙服務");
            }
            auto.waitFor();
            if (!captureReady) {
                setFloatyStatus("請允許螢幕擷取");
                if (!images.requestScreenCapture(false)) { L("沒有取得截圖權限"); return; }
                captureReady = true;
            }
            if (fromFloaty) {
                L("1 秒後開始…");
                sleep(1000);
            } else {
                L("3 秒後開始，切換到遊戲中…");
                app.launchPackage(GAME_PACKAGE);
                sleep(3000);
            }
            if (kind === "gift") runGift(names);
            else if (kind === "pagetest") L("頁數辨識測試：目前第 " + readPageNumber() + " 頁");
            else runSell(0);
        } catch (e) {
            L("發生錯誤：" + e);
        } finally {
            running = false;
            L(stopRequested ? "已停止" : "完成");
            sleep(1500);
            setFloatyStatus("待命中（" + (stopRequested ? "已停止" : "完成") + "）");
        }
    });
}

ui.btnGift.on("click", function () { startJob("gift"); });
ui.btnSell.on("click", function () { startJob("sell"); });
events.on("exit", function () { stopRequested = true; closeFloaty(); });
// 開啟 App 就顯示懸浮控制窗，可直接切到遊戲操作
showFloaty();
// 懸浮窗被拖到底部關掉後，回到本 App 時再顯示
ui.emitter.on("resume", function () { showFloaty(); });
