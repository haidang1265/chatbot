const $ = (id) => document.getElementById(id);
const K_PHIEN = "phien_id", K_TEN = "ten_nguoi_thu", K_KT = "chi_tiet_ky_thuat", K_DANG_NHAP = "ma_dang_nhap";
let phienId = sessionStorage.getItem(K_PHIEN);

/* ---------- cài đặt nhỏ ---------- */
$("ten").value = localStorage.getItem(K_TEN) || "";
$("ten").addEventListener("change", () => localStorage.setItem(K_TEN, $("ten").value.trim()));
try { if (localStorage.getItem(K_KT) === "1") { document.body.classList.add("chi-tiet"); $("ct-ky-thuat").checked = true; } } catch (e) {}
$("ct-ky-thuat").addEventListener("change", (e) => { document.body.classList.toggle("chi-tiet", e.target.checked); try { localStorage.setItem(K_KT, e.target.checked ? "1" : "0"); } catch (x) {} });

function bao(noiDung) { const t = $("thong-bao"); t.textContent = noiDung; try { if (t.matches(":popover-open")) t.hidePopover(); t.showPopover(); } catch (e) {}   // lên lớp trên cùng để không bị cửa sổ đang mở che
  t.classList.add("hien"); clearTimeout(bao.h); bao.h = setTimeout(() => t.classList.remove("hien"), 2600); }
function tieuDe() { let ma = null; try { ma = sessionStorage.getItem(K_DANG_NHAP); } catch (e) {} return ma ? {"X-Dang-Nhap": ma} : {}; }   // tài khoản đang dùng ở thẻ này (xem dang-ky.js)
async function goi(url, body, hetGioMs = 20000, dungLai = null) {      // fetch có giới hạn thời gian: mạng treo cũng không làm giao diện đứng
  const ac = dungLai || new AbortController(), h = setTimeout(() => ac.abort(), hetGioMs);
  try { return await fetch(url, {method: "POST", headers: {"Content-Type": "application/json", ...tieuDe()}, body: JSON.stringify(body), signal: ac.signal}); }
  finally { clearTimeout(h); }
}
function cuonXuong() { const l = $("log"); l.scrollTop = l.scrollHeight; }

/* ---------- dựng nội dung câu trả lời của trợ lý ---------- */
function el(tag, cls, text) { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }
function inDam(cha, text) {                       // **chữ đậm** → <strong>, không dùng innerHTML để tránh chèn mã
  text.split(/(\*\*[^*]+\*\*)/g).forEach(p => { if (/^\*\*[^*]+\*\*$/.test(p)) cha.appendChild(el("strong", null, p.slice(2, -2))); else if (p) cha.appendChild(document.createTextNode(p)); });
  return cha;
}
const RE_MON = /^(\d+)\. \[(.+?)\] (.+?) \((\d+) TC\)(?: – (.+))?$/;
const RE_TKB = /^- (.+?) \((.+?)\): (.+)$/;
const RE_BUOI = /(?:thứ (\d)|Chủ nhật) tiết (\d+)(?:–(\d+))?/g;
const LOAI = {"Theo lộ trình": "theo_lo_trinh", "Học lại": "hoc_lai", "Học bù": "hoc_bu", "Điều kiện TN": "dieu_kien", "Tự chọn": "tu_chon"};

function phanTichBuoi(s) {                        // "thứ 4 tiết 2–5; thứ 2 tiết 4–5" → [{thu, a, b}], null nếu không đúng dạng
  const kq = []; let con = s; let m; RE_BUOI.lastIndex = 0;
  while ((m = RE_BUOI.exec(s))) { kq.push({thu: m[1] ? +m[1] : 8, a: +m[2], b: +(m[3] || m[2])}); con = con.replace(m[0], ""); }
  return kq.length && /^[\s;,]*$/.test(con) ? kq : null;
}
function veTkb(ds) {
  const thus = new Set([2, 3, 4, 5, 6, 7]); let toiDa = 1;
  ds.forEach(c => c.buoi.forEach(b => { thus.add(b.thu); toiDa = Math.max(toiDa, b.b); }));
  const cot = [...thus].sort((a, b) => a - b), cha = el("div", "tkb"), luoi = el("div", "tkb-luoi");
  luoi.style.gridTemplateColumns = `34px repeat(${cot.length}, minmax(80px, 1fr))`;
  luoi.appendChild(el("div", "dau", ""));
  cot.forEach(t => luoi.appendChild(el("div", "dau", t === 8 ? "CN" : "Thứ " + t)));
  for (let t = 1; t <= toiDa; t++) {
    const s = el("div", "so-tiet", String(t)); s.style.gridRow = t + 1; s.style.gridColumn = 1; luoi.appendChild(s);
    cot.forEach((_, i) => { const o = el("div", "o"); o.style.gridRow = t + 1; o.style.gridColumn = i + 2; luoi.appendChild(o); });
  }
  let n = 0;
  ds.forEach((c, i) => c.buoi.forEach(b => {
    const k = el("div", "khoi k" + (i % 5)); k.style.setProperty("--i", n++);
    k.style.gridColumn = cot.indexOf(b.thu) + 2; k.style.gridRow = `${b.a + 1} / ${b.b + 2}`;
    k.title = `${c.ten} (${c.ma}) · ${b.thu === 8 ? "Chủ nhật" : "thứ " + b.thu}, tiết ${b.a}–${b.b}`;
    const nhom = (c.ma.match(/nhóm (\d+)/) || [])[1], pes = (c.ma.match(/^PES\d{4}/) || [])[0];   // thứ sinh viên cần khi đăng ký; thể chất có nhiều lớp cùng số nhóm nên ghi thêm mã
    k.appendChild(el("b", null, c.ten)); k.appendChild(el("small", null, (pes ? pes + ", " : "") + (nhom ? `nhóm ${nhom}, ` : "") + (b.b > b.a ? `tiết ${b.a}–${b.b}` : `tiết ${b.a}`)));
    luoi.appendChild(k);
  }));
  cha.appendChild(luoi); return cha;
}

function dungNoiDung(text) {
  const goc = el("div", "nd"), dong = text.split("\n"); let i = 0, doan = null;
  const dongDoan = () => { doan = null; };
  while (i < dong.length) {
    const d = dong[i], t = d.trim();
    if (!t) { dongDoan(); i++; continue; }
    let m;
    if ((m = t.match(RE_MON))) {                  // chuỗi dòng gợi ý môn → danh sách hàng kẻ
      dongDoan(); const ds = el("div", "mon");
      while (i < dong.length && (m = dong[i].trim().match(RE_MON))) {
        const loai = LOAI[m[2]] || "theo_lo_trinh", h = el("div", "hang");
        h.appendChild(el("span", "ten", m[3])); h.appendChild(el("span", "tc", m[4] + " TC"));
        h.appendChild(el("span", "loai loai-" + loai, m[2]));
        if (m[5]) h.appendChild(el("span", "ghi", m[5].replace(/^kỳ này chưa có lớp mở$/, "Kỳ này chưa có lớp mở")));
        ds.appendChild(h); i++;
      }
      goc.appendChild(ds); continue;
    }
    if ((m = t.match(RE_TKB)) && phanTichBuoi(m[3])) {   // chuỗi dòng lớp học → lưới thời khóa biểu
      dongDoan(); const ds = [];
      while (i < dong.length && (m = dong[i].trim().match(RE_TKB)) && phanTichBuoi(m[3])) { ds.push({ten: m[1], ma: m[2], buoi: phanTichBuoi(m[3])}); i++; }
      goc.appendChild(veTkb(ds)); continue;
    }
    if (/^Căn cứ:/.test(t)) { dongDoan(); goc.appendChild(el("div", "can-cu", t)); i++; continue; }
    if (/^\s+Căn cứ:/.test(d)) { dongDoan(); goc.appendChild(el("div", "can-cu", t)); i++; continue; }
    if (/^(Lưu ý|Về số tín chỉ|Lịch này chưa được đăng ký)/.test(t)) { dongDoan(); goc.appendChild(el("div", "luu-y", t)); i++; continue; }
    if (/^(- |\d+\. )/.test(t)) {                 // danh sách thường
      dongDoan(); const so = /^\d+\. /.test(t), ul = el(so ? "ol" : "ul", "ds");
      while (i < dong.length && (so ? /^\d+\. /.test(dong[i].trim()) : /^- /.test(dong[i].trim()))) { ul.appendChild(inDam(el("li"), dong[i].trim().replace(so ? /^\d+\. / : /^- /, ""))); i++; }
      goc.appendChild(ul); continue;
    }
    if (!doan) { doan = el("p"); goc.appendChild(doan); } else doan.appendChild(document.createTextNode("\n"));
    inDam(doan, t); i++;
  }
  return goc;
}

/* ---------- xin phép gửi một câu tới Gemini ---------- */
function goXinPhep() { document.querySelectorAll(".xin-gemini").forEach(x => x.remove()); }
function themXinPhep(luot, cau, hoSo, luotId, moSan, ganDay) {          // moSan=false: bot đã trả lời được, chỉ để một nút nhỏ; bấm vào mới hiện câu sẽ gửi
  goXinPhep();
  if (!moSan) {
    const n = el("button", "xin-gemini gon", "Hỏi Gemini để có câu trả lời riêng cho bạn"); n.type = "button";
    n.onclick = () => themXinPhep(luot, cau, hoSo, luotId, true, ganDay); luot.appendChild(n); return;
  }
  const h = el("div", "xin-gemini");
  h.appendChild(el("p", null, "Gửi tới Gemini của Google để có câu trả lời riêng cho bạn? Những thứ được gửi:"));
  const ds = el("dl"); const muc = (k, v) => { ds.appendChild(el("dt", null, k)); ds.appendChild(el("dd", null, v)); };
  muc("Câu hỏi", cau); if (ganDay) muc("Các câu vừa trao đổi", ganDay + " (kèm câu trợ lý đã trả lời)"); if (hoSo) muc("Thông tin của bạn", hoSo);
  muc("Dữ liệu kèm theo", "bảng môn, lớp và phòng học kỳ này của trường, kèm gợi ý trợ lý tính cho bạn");
  h.appendChild(ds);
  const hang = el("div", "hang-nut"), gui1 = el("button", "nut", "Đồng ý gửi"), khong = el("button", "nut", "Không gửi");
  gui1.type = khong.type = "button";
  gui1.onclick = () => traLoiXinPhep(luotId, true); khong.onclick = () => traLoiXinPhep(luotId, false);
  hang.append(gui1, khong); h.appendChild(hang); luot.appendChild(h); cuonXuong();
}
const CHO_GEMINI_MS = 180000;                             // dài hơn tổng thời gian máy chủ chịu chờ (khoảng 2 phút)
let thoiChoGemini = null;                                 // khác null khi đang chờ; gọi để thôi chờ
async function traLoiXinPhep(luotId, dongY) {
  if (dangXuLy) return;
  goXinPhep();
  if (!dongY) { goi("/chat/gemini", {phien_id: phienId, luot_id: luotId, dong_y: false}).catch(() => {}); return; }   // từ chối: máy chủ hủy lời xin phép, không gửi gì
  dangXuLy = true; datTraLoiNhanh([]); themToi("Gửi câu này tới Gemini");
  const cho = themBot("Đang hỏi Gemini"); cho.querySelector("p").classList.add("dang-soan");
  const dem = el("span", "dem-giay"), huy = el("button", "xin-gemini gon", "Không chờ nữa"); dem.setAttribute("aria-hidden", "true"); huy.type = "button";
  cho.append(dem, huy); cuonXuong();
  const t0 = Date.now(), nhip = setInterval(() => { const s = Math.round((Date.now() - t0) / 1000); if (s >= 3) dem.textContent = `Đã chờ ${s} giây`; }, 1000);
  const ac = new AbortController(); let thoi = false;
  thoiChoGemini = () => { thoi = true; goi("/chat/gemini", {phien_id: phienId, luot_id: luotId, dong_y: false}).catch(() => {}).finally(() => ac.abort()); };
  huy.onclick = () => { huy.disabled = true; thoiChoGemini(); };
  let loi = "Chưa kết nối được máy chủ nên chưa hỏi được Gemini.";
  try {
    const r = await goi("/chat/gemini", {phien_id: phienId, luot_id: luotId, dong_y: true}, CHO_GEMINI_MS, ac);
    if (r.ok) { const ra = await r.json(); cho.remove(); themBot(ra.tra_loi, ra); datTraLoiNhanh(ra.goi_y); capNhatNho(); loi = null; }
    else if (r.status === 401) { hienKhoa(); loi = "Cần mã truy cập trước khi hỏi Gemini."; }
    else loi = "Lời xin phép này đã hết hiệu lực. Bạn gửi lại câu hỏi nhé.";
  } catch (e) {}
  clearInterval(nhip); thoiChoGemini = null;
  if (loi) cho.replaceWith(themBot(thoi ? "Đã thôi chờ Gemini." : loi));      // thay đúng chỗ, không nhảy xuống dưới câu mới
  dangXuLy = false; xuLyHangDoi();
}

/* ---------- một lượt hội thoại ---------- */
function themToi(cau) { const l = el("div", "luot toi"); l.appendChild(el("div", "nd", cau)); $("cot").appendChild(l); cuonXuong(); return l; }
function dungThe(d) {                                      // thẻ xác nhận: nút chính chỉ mở trang đăng ký đã tích hoặc bỏ tích sẵn, chưa ghi nhận gì
  const t = el("div", "the"), hang = el("div", "hang-nut"), nut = (chu, chinh, lam) => { const b = el("button", "nut" + (chinh ? " chinh" : ""), chu); b.type = "button"; b.onclick = lam; hang.appendChild(b); };
  t.setAttribute("role", "group"); t.setAttribute("aria-label", d.tieu_de); t.appendChild(el("h3", null, d.tieu_de));
  d.dong.forEach(x => t.appendChild(el("p", /chỉ còn 1 chỗ/.test(x) ? "nhac" : null, x)));
  nut(d.nut, true, () => moDangKy(d.loai !== "huy", d)); nut(d.thoi, false, () => gui(d.thoi)); t.appendChild(hang); return t;
}
function themBot(text, ra) {
  const l = el("div", "luot bot"); l.appendChild(ra && ra.the && ra.the.tieu_de ? dungThe(ra.the) : dungNoiDung(text));
  if (ra) {
    const kt = el("div", "ky-thuat", `ý định: ${ra.y_dinh || "-"} · tin cậy ${Math.round((ra.do_tin_cay || 0) * 100)}%` + (ra.thoi_gian_ms ? ` · ${Math.round(ra.thoi_gian_ms)} ms` : "")); l.appendChild(kt);
    const dg = el("div", "danh-gia");
    const nut = (nhan, truong, giaTri, daChon) => {
      const n = el("button", null, nhan); n.type = "button"; n.setAttribute("aria-pressed", daChon ? "true" : "false");
      n.onclick = async () => { const r = await goi("/phan-hoi", {luot_id: ra.luot_id, [truong]: giaTri}); if (!r.ok) return bao("Chưa gửi được đánh giá, bạn thử lại nhé.");
        dg.querySelectorAll(`[data-t="${truong}"]`).forEach(x => x.setAttribute("aria-pressed", "false")); n.setAttribute("aria-pressed", "true"); };
      n.dataset.t = truong; return n;
    };
    dg.append(nut("Hữu ích", "huu_ich", true, ra.huu_ich === true), nut("Chưa ổn", "huu_ich", false, ra.huu_ich === false));
    if (ra.co_giai_thich) { dg.appendChild(el("span", "cach")); dg.appendChild(el("span", null, "Lời giải thích:")); dg.append(nut("Dễ hiểu", "hieu_giai_thich", true, false), nut("Khó hiểu", "hieu_giai_thich", false, false)); }
    if (ra.xin_gemini) themXinPhep(l, ra.xin_gemini, ra.xin_gemini_ho_so, ra.luot_id, ["can_hoi_lai", "CAN_HOI_LAI", "ngoai_pham_vi", "hoi_thieu_mon"].includes(ra.y_dinh), ra.xin_gemini_gan_day);
    l.appendChild(dg);
  }
  $("cot").appendChild(l); cuonXuong(); return l;
}
function datTraLoiNhanh(ds) {
  const c = $("nhanh"); c.replaceChildren();
  (ds || []).forEach(t => { const b = el("button", null, t); b.type = "button"; b.onclick = () => gui(t); c.appendChild(b); });
  requestAnimationFrame(cuonXuong);                // hàng gợi ý làm khung chat co lại: cuộn lại để dòng cuối không bị che
}

/* ---------- cột "trợ lý đang nhớ" ---------- */
async function capNhatNho() {
  let d = {};
  if (phienId) { try { const r = await fetch("/phien/" + phienId); if (r.ok) { const p = await r.json(); d = p.bot_dang_nho || {}; luuBanSao(p); } } catch (e) {} }
  const dong = [["Khóa", d.khoa], ["Học kỳ", d.hoc_ky], ["Hướng", d.huong], ["Số TC muốn học", d.tc_muon], ["Giờ muốn tránh", d.tranh],
                ["Môn đã đạt", (d.mon_dat || []).length || null], ["Môn chưa đạt", (d.mon_chua_dat || []).length ? d.mon_chua_dat.join(", ") : null]];
  const ul = $("nho"); ul.replaceChildren();
  dong.forEach(([k, v]) => { const li = el("li", v == null ? "trong" : ""); li.appendChild(el("span", null, k)); li.appendChild(el("span", null, v == null ? "chưa có" : String(v))); ul.appendChild(li); });
  const biet = dong.filter(([, v]) => v != null).length; $("dem-nho").textContent = biet ? biet + " mục" : ""; $("nut-nho").classList.toggle("co", biet > 0);
  const g = $("gia-dinh"), coBao = (d.mon_dat || []).length || (d.mon_chua_dat || []).length;
  if (d.hoc_ky > 1 && !coBao) { g.hidden = false; g.textContent = `Đang giả định bạn đã đạt các môn bắt buộc từ kỳ 1 đến kỳ ${d.hoc_ky - 1}.`; } else g.hidden = true;
}

/* ---------- gửi tin nhắn ---------- */
function chaoMung() {
  const l = el("div", "luot bot dau-trang");
  l.appendChild(el("h1", null, "Bạn cần đăng ký môn gì trong học kỳ này?"));
  l.appendChild(el("p", null, "Cho mình biết khóa và học kỳ của bạn. Mình gợi ý môn theo lộ trình, xếp thời khóa biểu không trùng lịch và giải thích vì sao."));
  const v = el("div", "vi-du");
  ["Mình khóa 2023, kỳ 5 nên học gì?", "Xếp thời khóa biểu giúp mình", "Giải tích 1 còn lớp nào không?"].forEach(t => { const b = el("button", null, t); b.type = "button"; b.onclick = () => gui(t); v.appendChild(b); });
  l.appendChild(v);
  const g = el("p", "ghi-rieng-tu"); g.hidden = true; l.appendChild(g); $("cot").appendChild(l);
  fetch("/suc-khoe").then(r => r.ok ? r.json() : null).then(d => {       // nói rõ dữ liệu đi đâu, theo đúng cấu hình đang chạy
    if (!d) return;
    const may = d.may_khac ? "máy đang chạy trợ lý" : "máy này", ngoai = d.may_khac ? "ra khỏi máy đó" : "ra ngoài máy";
    let t = `Mình lưu câu hỏi của bạn (đã che email, số điện thoại, mã sinh viên) trên ${may}` + (d.giu_ngay > 0 ? `, tối đa ${d.giu_ngay} ngày` : "") + " để cải thiện trợ lý" + (d.ma_hoa ? ", có mã hóa bằng mật khẩu" : "") + ". Bạn xóa được bất cứ lúc nào bằng nút “Xóa cuộc trò chuyện”.";
    t += d.agent && d.agent !== "tat" ? ` Không có gì được gửi ${ngoai}, trừ khi bạn bấm đồng ý hỏi Gemini của Google; bạn luôn thấy trước những gì được gửi.` : ` Không câu nào được gửi ${ngoai}.`;
    g.textContent = t; g.hidden = false;
  }).catch(() => {});
}
/* ---------- gửi tin nhắn: hàng đợi, tự thử lại, giữ tin khi mất kết nối ---------- */
const K_BANSAO = "ban_sao_hoi_thoai", TOI_DA_THU = 3;
let hangDoi = [], dangXuLy = false, canh = null;
const nghi = (ms) => new Promise(r => setTimeout(r, ms));
const maYeuCau = () => (window.crypto && crypto.randomUUID) ? crypto.randomUUID() : Date.now().toString(36) + Math.random().toString(36).slice(2, 12);

function luuBanSao(p) {                                   // chỉ lưu những gì máy chủ đã trả về (đã che email, số điện thoại, mã sinh viên); sessionStorage nên đóng thẻ là mất, máy dùng chung không để lại
  try { sessionStorage.setItem(K_BANSAO, JSON.stringify({phien: p.phien_id, nho: p.bot_dang_nho, luot: (p.lich_su || []).slice(-40)})); } catch (e) {}
}
function docBanSao() { try { const b = JSON.parse(sessionStorage.getItem(K_BANSAO) || "null"); return b && b.phien === phienId ? b : null; } catch (e) { return null; } }
function xoaBanSao() { try { sessionStorage.removeItem(K_BANSAO); localStorage.removeItem(K_BANSAO); } catch (e) {} }

function hienMatMang(hien) { $("mat-mang").hidden = !hien; requestAnimationFrame(cuonXuong); }   // khung chat co lại khi hiện thanh báo, cuộn lại để tin cuối không bị khuất
function batCanhGac() { hienMatMang(true); if (!canh) canh = setInterval(kiemTraKetNoi, 8000); }
async function kiemTraKetNoi() {
  try {
    const r = await fetch("/suc-khoe", {cache: "no-store", signal: window.AbortSignal && AbortSignal.timeout ? AbortSignal.timeout(5000) : undefined});
    if (r.ok) { clearInterval(canh); canh = null; hienMatMang(false); if (hangDoi.length) bao("Đã kết nối lại, đang gửi tin nhắn đang chờ."); xuLyHangDoi(); return true; }
  } catch (e) {}
  return false;
}
window.addEventListener("offline", batCanhGac);
window.addEventListener("online", kiemTraKetNoi);
$("mm-thu-lai").onclick = async () => { $("mm-thu-lai").disabled = true; const ok = await kiemTraKetNoi(); $("mm-thu-lai").disabled = false; if (!ok) bao("Vẫn chưa kết nối được. Mình sẽ tự thử lại."); };

async function guiMotLan(tin) {                           // trả {ra} | {phienMat} | {loi: "mang"|"ban"|"yeu-cau"}
  for (let lan = 1; ; lan++) {
    try {
      const r = await goi("/chat", {cau: tin.cau, phien_id: phienId, nguoi_thu: $("ten").value.trim() || null, ma_yeu_cau: tin.ma});
      if (r.ok) return {ra: await r.json()};
      if (r.status === 401) return {loi: "khoa"};
      if (r.status === 404) return {phienMat: true};
      if (r.status === 429) { const s = Math.min(+r.headers.get("Retry-After") || 5, 30); if (lan > TOI_DA_THU) return {loi: "ban"}; await nghi(s * 1000); continue; }
      if (r.status >= 500 && lan < TOI_DA_THU) { await nghi(1000 * 2 ** (lan - 1)); continue; }
      return {loi: r.status >= 500 ? "mang" : "yeu-cau"};
    } catch (e) {                                         // mất mạng, hết giờ chờ hoặc máy chủ đang tắt
      if (lan < TOI_DA_THU) { await nghi(1000 * 2 ** (lan - 1)); continue; }
      return {loi: "mang"};
    }
  }
}

async function xuLyHangDoi() {
  if (dangXuLy) return;
  dangXuLy = true;
  while (hangDoi.length) {
    const tin = hangDoi[0];
    tin.cho = tin.cho || themBot("Đang soạn"); tin.cho.querySelector("p").classList.add("dang-soan"); tin.luotToi.classList.remove("chua-gui");
    let kq = await guiMotLan(tin);
    if (kq.phienMat && !tin.daThuPhienMoi) { tin.daThuPhienMoi = true; phienId = null; sessionStorage.removeItem(K_PHIEN); xoaBanSao(); kq = await guiMotLan(tin); }
    if (kq.loi === "mang") {                              // giữ nguyên tin trong hàng đợi, đợi có kết nối rồi gửi tiếp (cùng mã yêu cầu nên không bị xử lý hai lần)
      tin.cho.remove(); tin.cho = null;
      hangDoi.forEach(x => x.luotToi.classList.add("chua-gui"));
      batCanhGac(); break;
    }
    if (kq.loi === "khoa") {                              // máy chủ khởi động lại với mã mới: giữ tin, xin mã rồi gửi tiếp
      tin.cho.remove(); tin.cho = null; hangDoi.forEach(x => x.luotToi.classList.add("chua-gui")); hienKhoa(); break;
    }
    hangDoi.shift(); tin.cho.remove();
    if (kq.ra) {
      const ra = kq.ra; phienId = ra.phien_id; sessionStorage.setItem(K_PHIEN, phienId);
      themBot(ra.tra_loi, ra); if (!hangDoi.length) datTraLoiNhanh(ra.goi_y); capNhatNho();
      if (!hangDoi.length && ra.y_dinh === "xin_dang_ky") moDangKy(true);                      // mở trang đăng ký, tích sẵn các môn để sinh viên tự xác nhận
      if (!hangDoi.length && ra.y_dinh === "mo_huy") moDangKy(false, ra.the);                  // đã đồng ý trên thẻ hủy: mở trang với các môn đó đã bỏ tích
      if (ra.chuyen_nguoi) bao("Nếu vẫn chưa ổn, bấm “Kết thúc” và chọn “Mình cần người hỗ trợ”.");
    } else {
      themBot(kq.loi === "ban" ? "Máy chủ đang bận. Bạn đợi một lát rồi gửi lại nhé."
        : "Tin nhắn này chưa gửi được (có thể quá dài hoặc không hợp lệ). Bạn rút gọn hoặc viết lại rồi gửi nhé.");
      tin.luotToi.classList.add("chua-gui");
    }
  }
  dangXuLy = false;
  if (!hangDoi.length && !document.querySelector("main").dataset.trang) $("o").focus();
}

function gui(cau) {
  cau = cau.trim(); if (!cau) return;
  datTraLoiNhanh([]); goXinPhep(); document.querySelectorAll(".the button").forEach(b => { b.disabled = true; });      // sang câu khác thì thẻ cũ hết hiệu lực
  const dau = document.querySelector(".dau-trang"); if (dau) dau.remove();
  const luotToi = themToi(cau); $("o").value = ""; tuCao();
  if (thoiChoGemini) thoiChoGemini();                     // hỏi câu mới trong lúc chờ: thôi chờ để trả lời câu mới ngay
  hangDoi.push({cau, ma: maYeuCau(), luotToi, cho: null});
  xuLyHangDoi();
}
function tuCao() { const o = $("o"); o.style.height = "auto"; o.style.height = Math.min(o.scrollHeight, 140) + "px"; }
$("o").addEventListener("input", tuCao);
$("o").addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); gui($("o").value); } });
$("form").addEventListener("submit", (e) => { e.preventDefault(); gui($("o").value); });

/* ---------- cuộc trò chuyện mới / kết thúc ---------- */
$("moi").onclick = () => { phienId = null; sessionStorage.removeItem(K_PHIEN); xoaBanSao(); hangDoi = []; $("cot").replaceChildren(); datTraLoiNhanh([]); chaoMung(); capNhatNho(); $("o").focus(); };
function ganXoaHaiBuoc(nut, nhanDau) {                   // bấm hai lần trong 4 giây mới xóa; không dùng hộp xác nhận của trình duyệt
  let cho = null;
  nut.onclick = async () => {
    if (!phienId) return bao("Chưa có cuộc trò chuyện nào để xóa.");
    if (!cho) { nut.textContent = "Bấm lần nữa để xóa"; cho = setTimeout(() => { nut.textContent = nhanDau; cho = null; }, 4000); return; }
    clearTimeout(cho); cho = null; nut.textContent = nhanDau;
    try {
      const r = await fetch("/phien/" + phienId, {method: "DELETE"});
      if (r.ok || r.status === 404) { if ($("hop-kt").open) $("hop-kt").close(); $("moi").onclick(); bao("Đã xóa cuộc trò chuyện này."); }
      else bao("Chưa xóa được, bạn thử lại nhé.");
    } catch (e) { bao("Chưa kết nối được máy chủ nên chưa xóa được."); }
  };
}
ganXoaHaiBuoc($("xoa-phien"), "Xóa cuộc trò chuyện này");
ganXoaHaiBuoc($("xoa-kt"), "Xóa cuộc trò chuyện");
$("ket-thuc").onclick = () => { if (!phienId) return bao("Bạn hãy trò chuyện với trợ lý trước đã nhé."); $("hop-kt").showModal(); };
$("huy-kt").onclick = () => $("hop-kt").close();
$("form-kt").addEventListener("submit", async (e) => {
  e.preventDefault();
  const kq = document.querySelector("input[name=kq]:checked").value, ghi = $("ghi-chu").value.trim();
  const r = await goi(`/phien/${phienId}/ket-thuc`, {ket_qua: kq, ghi_chu: ghi || null});
  $("hop-kt").close(); $("ghi-chu").value = "";
  bao(r.ok ? "Đã ghi nhận phản hồi. Cảm ơn bạn!" : "Chưa gửi được phản hồi, bạn thử lại nhé.");
});

/* ---------- khởi động: khôi phục phiên nếu có ---------- */
function dungLaiLichSu(luot) {
  luot.forEach(l => { themToi(l.cau); themBot(l.tra_loi, {luot_id: l.luot_id, y_dinh: l.y_dinh, do_tin_cay: l.do_tin_cay, huu_ich: l.huu_ich, co_giai_thich: /Căn cứ/.test(l.tra_loi)}); });
}
/* ---------- mã truy cập ---------- */
const layMa = (s) => { const m = /[#&?]ma=([^&\s]+)/.exec(s); return m ? m[1] : s.trim(); };
async function nopMa(ma) { try { return (await goi("/vao", {ma})).ok; } catch (e) { return false; } }
function hienKhoa() { if (!$("hop-khoa").open) { $("loi-khoa").textContent = ""; $("hop-khoa").showModal(); } }
function daMoKhoa() { if ($("hop-khoa").open) $("hop-khoa").close(); $("ma-vao").value = ""; if (daDung) { xuLyHangDoi(); capNhatNho(); } else khoiDong(); }
$("hop-khoa").addEventListener("cancel", (e) => e.preventDefault());
$("form-khoa").addEventListener("submit", async (e) => {
  e.preventDefault();
  const ma = layMa($("ma-vao").value); if (!ma) return;
  if (await nopMa(ma)) daMoKhoa(); else $("loi-khoa").textContent = "Mã không đúng. Mỗi lần khởi động lại trợ lý có một mã mới.";
});
async function dungMaTrenDuongDan() {                      // #ma=... không bao giờ được trình duyệt gửi lên máy chủ trong URL; dùng xong xóa khỏi thanh địa chỉ
  if (!/^#ma=/.test(location.hash)) return false;
  const ma = layMa(location.hash); history.replaceState(null, "", location.pathname);
  return nopMa(ma);
}
window.addEventListener("hashchange", async () => { if (await dungMaTrenDuongDan()) daMoKhoa(); });

let daDung = false;
async function khoiDong() {
  try { const r = await fetch("/vao", {cache: "no-store"}); if (r.ok && !(await r.json()).da_vao) return hienKhoa(); } catch (e) {}   // mất kết nối: để phần dưới xử lý
  daDung = true;
  if (phienId) {
    try {
      const r = await fetch("/phien/" + phienId);
      if (r.ok) {
        const p = await r.json();
        luuBanSao(p);
        if (p.lich_su.length) {
          dungLaiLichSu(p.lich_su);
          const xin = (p.bot_dang_nho || {}).xin_gemini, cuoi = p.lich_su[p.lich_su.length - 1];
          if (xin) themXinPhep($("cot").lastElementChild, xin.cau, xin.ho_so, cuoi.luot_id, xin.cuu || cuoi.y_dinh === "ngoai_pham_vi");
        } else chaoMung();
        capNhatNho(); return;
      }
    } catch (e) {                                         // không nối được máy chủ: hiện bản đã lưu trên máy để bạn vẫn đọc lại được
      const b = docBanSao();
      if (b && b.luot.length) { dungLaiLichSu(b.luot); batCanhGac(); bao("Chưa kết nối được máy chủ. Đang hiện bản lưu trên máy bạn."); return; }
      chaoMung(); batCanhGac(); return;
    }
    phienId = null; sessionStorage.removeItem(K_PHIEN); xoaBanSao();
  }
  chaoMung(); capNhatNho();
}
if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});   // để mở lại được giao diện khi máy chủ tắt
dungMaTrenDuongDan().then(khoiDong);
