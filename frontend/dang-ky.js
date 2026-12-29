/* Đăng nhập, trang đăng ký học phần và trang kết quả. Nạp sau app.js, dùng chung các hàm el, goi, bao, veTkb, themBot ở đó.
   Tích hay bỏ tích chỉ là dự định, nằm trên trình duyệt. Chỉ nút xác nhận mới đăng ký hoặc hủy thật; chat và Gemini chỉ mở được trang và tích, bỏ tích sẵn. */
const K_KHACH = "vao_khong_dang_nhap", KHONG_NOI_DUOC = "Chưa kết nối được máy chủ. Bạn thử lại sau ít giây nhé.", TOI_DA_CHON = 20;
let nguoi = null;                                          // {ten, ho_ten, vai_tro} của thẻ này; mã đăng nhập nằm trong sessionStorage nên mỗi thẻ một tài khoản
let sauDangNhap = null, chuTruoc = null;                   // việc cần làm tiếp sau khi đăng nhập; người vừa dùng thẻ này

async function lay(url) { return fetch(url, {headers: tieuDe(), cache: "no-store"}); }
async function loiTu(r, macDinh) { try { const d = await r.json(); return typeof d.detail === "string" ? d.detail : d.loi || macDinh; } catch (e) { return macDinh; } }
const nho = {doc: (k) => { try { return sessionStorage.getItem(k); } catch (e) { return null; } }, ghi: (k, v) => { try { v == null ? sessionStorage.removeItem(k) : sessionStorage.setItem(k, v); } catch (e) {} }};

/* ---------- đăng nhập ---------- */
function hienTaiKhoan() {
  $("tai-khoan").querySelector(".chu").textContent = nguoi ? "Đăng xuất" : "Đăng nhập"; $("mo-kq").hidden = $("o-nguoi").hidden = !nguoi;
  $("ten-dn").textContent = nguoi ? nguoi.ho_ten : ""; $("chu-cai").textContent = nguoi ? nguoi.ho_ten.trim().split(/\s+/).pop().slice(0, 2).toUpperCase() : "";
}
function quenDangNhap() { if (nguoi) chuTruoc = nguoi.ten; nguoi = null; nho.ghi(K_DANG_NHAP, null); hienTaiKhoan(); }
function hienDangNhap(roi, loi) {
  sauDangNhap = roi || null; doiTrang("");
  $("loi-dn").textContent = loi || ""; $("man-dn").hidden = false; $("app").inert = true; $("dn-ten").focus();
}
function anDangNhap() { $("man-dn").hidden = true; $("app").inert = false; $("dn-mk").value = ""; }
async function kiemTraDangNhap() {
  hienTaiKhoan();
  if (!nho.doc(K_DANG_NHAP)) { if (Object.values(TRANG).includes(location.hash)) history.replaceState(null, "", location.pathname); if (!nho.doc(K_KHACH)) hienDangNhap(); return; }
  try {
    const r = await lay("/toi"); if (!r.ok) return;
    nguoi = (await r.json()).nguoi;
    if (!nguoi) { quenDangNhap(); return hienDangNhap(null, "Phiên đăng nhập đã hết. Bạn đăng nhập lại nhé."); }
    if (nguoi.vai_tro === "admin") { location.href = "/quan-tri"; return; }
    hienTaiKhoan(); theoDuongDan();
  } catch (e) {}                                           // mất kết nối: vẫn cho đọc lại cuộc trò chuyện đã lưu trên máy
}
$("hien-mk").onclick = () => { const o = $("dn-mk"), hien = o.type === "password"; o.type = hien ? "text" : "password"; $("hien-mk").textContent = hien ? "Ẩn" : "Hiện"; $("hien-mk").setAttribute("aria-pressed", hien); $("hien-mk").setAttribute("aria-label", hien ? "Ẩn mật khẩu" : "Hiện mật khẩu"); o.focus(); };
$("vao-thu").onclick = () => { sauDangNhap = null; nho.ghi(K_KHACH, "1"); anDangNhap(); $("o").focus(); };
$("form-dn").addEventListener("submit", async (e) => {
  e.preventDefault();
  const nut = $("nut-dn"); nut.disabled = true; nut.textContent = "Đang đăng nhập…"; $("loi-dn").textContent = "";
  try {
    const r = await goi("/dang-nhap", {ten: $("dn-ten").value.trim(), mat_khau: $("dn-mk").value});
    if (r.status === 401 && !(await r.clone().json()).detail) hienKhoa();                    // chưa nộp mã truy cập của máy chủ
    else if (!r.ok) { $("loi-dn").textContent = await loiTu(r, "Chưa đăng nhập được, bạn thử lại nhé."); $("dn-mk").select(); }
    else {
      const d = await r.json(); nho.ghi(K_DANG_NHAP, d.ma);
      if (d.vai_tro === "admin") { location.href = "/quan-tri"; return; }
      if (chuTruoc !== d.ten) boChon();
      nguoi = d; anDangNhap(); hienTaiKhoan(); bao("Đã đăng nhập: " + d.ho_ten); $("o").focus();
      const viec = sauDangNhap; sauDangNhap = null; if (viec) viec();
    }
  } catch (x) { $("loi-dn").textContent = KHONG_NOI_DUOC; }
  nut.disabled = false; nut.textContent = "Đăng nhập";
});
$("tai-khoan").onclick = async () => {
  if (!nguoi) return hienDangNhap();
  try { await goi("/dang-xuat", {}); } catch (e) {}
  quenDangNhap(); boChon(); nho.ghi(K_KHACH, null); $("moi").onclick(); hienDangNhap();      // người dùng sau không thấy cuộc trò chuyện và các môn đang chọn của người trước
};

/* ---------- chuyển trang: trò chuyện, đăng ký, kết quả. Nút quay lại của trình duyệt dùng được ---------- */
const TRANG = {dk: "#dang-ky", kq: "#ket-qua"}, chinh = document.querySelector("main");
function doiTrang(t, ghi = true) {
  const cu = chinh.dataset.trang || ""; if (cu === t) return; if (t !== "dk") clearTimeout(henCho);
  if (t) chinh.dataset.trang = t; else delete chinh.dataset.trang;
  $("trang-dk").hidden = t !== "dk"; $("trang-kq").hidden = t !== "kq"; $("nhanh").inert = !!t;
  [["mo-chat", ""], ["mo-dk", "dk"], ["mo-kq", "kq"]].forEach(([id, x]) => x === t ? $(id).setAttribute("aria-current", "page") : $(id).removeAttribute("aria-current"));
  thuTam(!!t && window.innerWidth < 1500);                 // màn hình không quá rộng: thu thanh bên để trang có chỗ
  if (ghi) history.pushState(null, "", t ? TRANG[t] : location.pathname);
  if (t) $(t === "dk" ? "dk-tieu-de" : "kq-tieu-de").focus(); else { cuonXuong(); if (!HEP.matches && $("man-dn").hidden) $("o").focus(); }
}
function theoDuongDan() { const h = location.hash; h === TRANG.dk ? moDangKy(false, null, false) : h === TRANG.kq ? moKetQua(false) : doiTrang("", false); }
window.addEventListener("popstate", () => { if (!/^#ma=/.test(location.hash)) nguoi ? theoDuongDan() : doiTrang("", false); });
$("mo-chat").onclick = $("dong-dk").onclick = $("dong-kq").onclick = () => doiTrang("");
$("moi").addEventListener("click", () => doiTrang(""));

/* ---------- trang đăng ký ---------- */
let dk = {lop: [], dot_mo: true, hoc_ky: ""}, daDk = [], daHuy = [], hang = new Map();        // dữ liệu máy chủ vừa trả
let chon = new Set(), boDk = new Set(), doiTu = new Map(), goiY = new Set(), maGui = null;     // lớp định đăng ký; lớp đã đăng ký định hủy; lớp mới -> lớp cũ khi đổi nhóm; lớp trợ lý đưa sang; mã yêu cầu dùng lại khi gửi lại do mất mạng
function boChon() { chon = new Set(); boDk = new Set(); doiTu = new Map(); goiY = new Set(); maGui = null; }
const lopTheoMa = (m) => dk.lop.find(x => x.ma_lop === m), tongTc = (ds) => ds.reduce((t, x) => t + x.tc, 0);
const conGiu = () => daDk.filter(x => !boDk.has(x.ma_lop)), dangChon = () => [...chon].map(lopTheoMa);
const tenThu = (t) => t === 8 ? "Chủ nhật" : "Thứ " + t, tenTiet = (a, b) => b > a ? `tiết ${a}–${b}` : `tiết ${a}`;
function trungGio(x, y) { for (const [t, a, b] of x.buoi) for (const [u, c, d] of y.buoi) if (t === u && Math.max(a, c) <= Math.min(b, d)) return `${tenThu(t).toLowerCase()} ${tenTiet(Math.max(a, c), Math.min(b, d))}`; return ""; }
function oLich(x) { const o = el("td", "lich"); if (!x.buoi.length) o.textContent = "Chưa có lịch"; x.buoi.forEach(([t, a, b], i) => o.appendChild(el("span", null, `${tenThu(t)}, ${tenTiet(a, b)}` + (x.phong[i] ? `, ${x.phong[i]}` : "")))); return o; }
function baoDk(cau, ds, kieu) {                            // kieu: "tot" đã ghi nhận, "tin" điều cần biết, "het" môn đang tích vừa hết chỗ, không có: lỗi
  if (kieu !== "het") tinHet = [];
  const h = $("dk-bao"); h.replaceChildren(); h.hidden = !cau; h.className = kieu || ""; if (!cau) return;
  h.appendChild(el("p", null, cau)); if (ds && ds.length) { const u = el("ul"); ds.forEach(t => u.appendChild(el("li", null, t))); h.appendChild(u); }
}
/* Số chỗ tự cập nhật khi trang đăng ký đang được xem. Ẩn thẻ trình duyệt hoặc sang trang khác thì ngừng hỏi, quay lại thì hỏi ngay. */
const NHIP_CHO = 5000; let henCho = 0, luotCho = 0, tinHet = [];     // luotCho: đổi mỗi khi tải lại hoặc gửi xác nhận, để bỏ câu trả lời đã cũ
const dangXem = () => chinh.dataset.trang === "dk" && !document.hidden && !!nguoi;
function hen(ms = NHIP_CHO) { clearTimeout(henCho); henCho = dangXem() ? setTimeout(hoiCho, ms) : 0; }
function ghiGio(loi) { const o = $("dk-gio"); o.textContent = loi || "Số chỗ cập nhật lúc " + new Date().toLocaleTimeString("vi-VN", {hour12: false}) + "."; o.classList.toggle("cu", !!loi); }
async function hoiCho() {
  clearTimeout(henCho); if (!dangXem()) return;
  const luot = luotCho; let cho = NHIP_CHO;
  try {
    const r = await fetch("/dang-ky/so-cho", {headers: tieuDe(), cache: "no-store", signal: AbortSignal.timeout(8000)});
    if (luot !== luotCho) return;                          // vừa tải lại hoặc đang gửi xác nhận: dữ liệu này đã cũ
    if (r.status === 401) return ghiGio("Phiên đăng nhập đã hết nên số chỗ không còn được cập nhật.");
    if (!r.ok) throw r.status;
    const d = await r.json(), het = [...chon].some(m => !d.lop[m] || d.lop[m][2] <= 0), m = het ? await lay("/dang-ky") : null, cua = m && m.ok ? await m.json() : null;
    if (luot !== luotCho) return;
    if (cua) { daDk = cua.hien_tai; daHuy = cua.da_huy; daDk.forEach(x => { if (chon.has(x.ma_lop)) { chon.delete(x.ma_lop); doiTu.delete(x.ma_lop); } }); boDk = new Set([...boDk].filter(m => daDk.some(x => x.ma_lop === m))); }      // chỗ cuối có khi do chính bạn vừa lấy ở thẻ khác
    if (cua && maGui && !chon.size && !boDk.size) { maGui = null; capNhatBang(); baoDk("Lần gửi trước đã được ghi nhận, bạn không cần bấm lại.", null, "tot"); }
    capNhatCho(d); ghiGio();
  } catch (e) { if (luot !== luotCho) return; ghiGio("Chưa cập nhật được, số chỗ có thể đã cũ."); cho = 3 * NHIP_CHO; }
  hen(cho);
}
function capNhatCho(d) {
  let doi = d.dot_mo !== dk.dot_mo; dk.dot_mo = d.dot_mo;
  dk.lop.forEach(x => {
    const [da, si, con, dong] = d.lop[x.ma_lop] || [x.da_dang_ky, x.si_so, 0, true]; if (da === x.da_dang_ky && si === x.si_so && con === x.con && dong === x.dong) return;
    Object.assign(x, {da_dang_ky: da, si_so: si, con, dong}); doi = true;
    const o = hang.get(x.ma_lop).si; o.textContent = `${da}/${si}`; o.classList.remove("vua-doi"); void o.offsetWidth; o.classList.add("vua-doi");
  });
  if (!doi) return;                                        // không có gì đổi thì không vẽ lại
  const dinhHuy = new Set(boDk), mat = maGui ? [] : dangChon().filter(x => x.con <= 0 || x.dong); mat.forEach(x => boLop(x.ma_lop));      // maGui còn: lần gửi trước mất mạng, có thể chính mình đã lấy được chỗ, đợi bấm lại để biết
  mat.forEach(x => {
    maGui = null; const conLai = dangChon();
    const giu = daDk.filter(y => dinhHuy.has(y.ma_lop) && (y.ma_hoc_phan === x.ma_hoc_phan || trungGio(x, y)) && !conLai.some(z => z.ma_hoc_phan === y.ma_hoc_phan || trungGio(y, z)));
    giu.forEach(y => boDk.delete(y.ma_lop));               // định hủy môn cũ để nhường chỗ cho môn này: môn này mất rồi thì môn cũ được giữ
    const dangCo = [...conGiu(), ...conLai], khac = giu.some(y => y.ma_hoc_phan === x.ma_hoc_phan) ? null : dk.lop.find(y => y.ma_hoc_phan === x.ma_hoc_phan && y.con > 0 && !y.dong && !dangCo.some(z => z.ma_hoc_phan === y.ma_hoc_phan || trungGio(y, z)));
    tinHet.push(`${x.ten} (${x.nhan}) ${x.dong ? "vừa bị đóng" : "vừa hết chỗ"} nên mình đã bỏ tích.` + (giu.length ? ` Mình giữ lại ${giu.map(y => `${y.ten} (${y.nhan})`).join(", ")} cho bạn.` : "")
      + (khac ? ` Lớp ${khac.nhan} (${khac.buoi.map(([t, a, b]) => `${tenThu(t).toLowerCase()} ${tenTiet(a, b)}`).join("; ")}) còn ${khac.con} chỗ và không trùng lịch.` : ""));
  });
  const o = document.activeElement, nhan = $("dk-chon").contains(o) ? o.getAttribute("aria-label") : null;       // vẽ lại khung bên phải thì trả tiêu điểm về đúng nút
  capNhatBang();
  if (nhan) ([...$("dk-chon").querySelectorAll("button")].find(b => b.getAttribute("aria-label") === nhan) || $("tt-chon")).focus();
  if (mat.length) tinHet.length === 1 ? baoDk(tinHet[0], null, "het") : baoDk("Có môn bạn đang tích không còn đăng ký được:", tinHet, "het");
}
document.addEventListener("visibilitychange", () => { if (dangXem()) hoiCho(); else hen(); });
async function taiDk() {                                   // true nếu tải xong; hết phiên thì mở màn hình đăng nhập
  const [a, b] = await Promise.all([lay("/dang-ky/mon-mo"), lay("/dang-ky")]);
  if (a.status === 401 || b.status === 401) { quenDangNhap(); hienDangNhap(() => moDangKy(false), "Phiên đăng nhập đã hết. Bạn đăng nhập lại nhé."); return false; }
  if (!a.ok || !b.ok) { bao(await loiTu(a.ok ? b : a, "Chưa mở được trang đăng ký.")); return false; }
  dk = await a.json(); luotCho++; ghiGio(); const m = await b.json(); daDk = m.hien_tai; daHuy = m.da_huy;
  daDk.forEach(x => chon.delete(x.ma_lop)); [...chon].forEach(x => lopTheoMa(x) || chon.delete(x));
  boDk = new Set([...boDk].filter(m => daDk.some(x => x.ma_lop === m)));
  return true;
}
async function moDangKy(tuChat, the, ghi = true) {         // the: thẻ sinh viên vừa đồng ý trong chat, {loai, dong, huy}
  if (!nguoi) return hienDangNhap(() => moDangKy(tuChat, the));
  try {
    let bai = null, thay = [];
    if (tuChat && phienId) {
      const r = await goi("/dang-ky/xem-truoc", {phien_id: phienId});
      if (r.ok) { const d = await r.json(); if (d.lop.length) { boChon(); bai = d.lop; thay = d.huy; goiY = new Set(bai.map(x => x.ma_lop)); chon = new Set(bai.filter(x => x.trang_thai === "duoc").map(x => x.ma_lop)); boDk = new Set(thay.map(x => x.ma_lop)); } }
    }
    const huy = the && the.loai === "huy"; if (huy) { boChon(); boDk = new Set(the.huy); }
    if (!await taiDk()) return;
    baoDk();
    const hong = (bai || []).filter(x => x.trang_thai === "khong"), tin = [];
    if (huy) boDk.size ? baoDk(`Đã bỏ tích ${boDk.size} môn. Chưa môn nào bị hủy cho tới khi bạn bấm “${tenNut()}”. Muốn giữ môn nào, bạn tích lại môn đó.`, null, "tin") : baoDk("Các môn này không còn trong đăng ký của bạn.", null, "tin");
    else if (tuChat && !bai) baoDk("Bạn chưa có lịch nào từ trợ lý. Bạn tự tích môn ở bảng dưới đây, hoặc nhờ trợ lý xếp lịch trước.", null, "tin");
    else if (bai) {
      if (thay.length) tin.push(`Đã bỏ tích ${thay.map(x => x.ten).join(", ")} vì lịch mới không còn môn này. Muốn giữ, bạn tích lại.`);
      else if (the && the.dong) tin.push(...the.dong);
      hong.forEach(x => tin.push(`Chưa tích được ${x.ten} (${x.nhan}): ${x.ly_do}`));
      const dau = "Đã tích sẵn lịch trợ lý vừa đưa. "; if (tin.length) baoDk(dau + (tin.length === 1 ? tin[0] : "Bạn xem lại các điểm này rồi xác nhận nhé."), tin.length > 1 ? tin : null, "tin");
    }
    $("dk-tim").value = ""; $("dk-chi-duoc").checked = false; dungBang(); doiTrang("dk", ghi); hen();
    document.querySelectorAll("#trang-dk .cuon").forEach(x => { x.scrollTop = 0; }); $("trang-dk").scrollTop = 0;
  } catch (e) { bao(KHONG_NOI_DUOC); }
}
function dungBang() {                                      // dựng các hàng một lần; mỗi lần tích chỉ cập nhật trạng thái nên không mất chỗ đang cuộn
  $("dk-ky").textContent = `${dk.hoc_ky}. Hệ thống đăng ký học cho sinh viên BCSE.`;
  const cua = new Set(daDk.map(x => x.ma_lop)), bac = (x) => boDk.has(x.ma_lop) ? 0 : chon.has(x.ma_lop) || (goiY.has(x.ma_lop) && !cua.has(x.ma_lop)) ? 1 : cua.has(x.ma_lop) ? 2 : 3;
  hang = new Map(); const than = $("dk-mo"), ds = [...dk.lop].sort((a, b) => bac(a) - bac(b)); than.replaceChildren();      // việc cần xem lại nằm trên cùng
  ds.forEach(x => {
    const si = el("td", "so si", `${x.da_dang_ky}/${x.si_so}`), h = el("tr"), o1 = el("td", "tich"), o = el("input"); o.type = "checkbox"; o.value = x.ma_lop; o.setAttribute("aria-label", `Chọn ${x.ten}, ${x.nhan}`); o.onchange = () => tich(x, o.checked); o1.appendChild(o);
    h.onclick = (e) => { if (e.target !== o && !o.disabled && !String(getSelection())) o.click(); };           // bấm chỗ nào trên hàng cũng tích được
    const ten = el("td"); ten.append(el("b", null, x.ten), el("small", "ma", x.nhan)); if (goiY.has(x.ma_lop)) ten.appendChild(el("small", "goi-y", "Trợ lý gợi ý"));
    const tt = el("td", "tt");
    h.append(o1, ten, el("td", "so tc", x.tc), el("td", "nhom", x.nhan), oLich(x), si, tt);
    hang.set(x.ma_lop, {h, o, tt, si, tim: khongDau(`${x.ten} ${x.nhan} ${x.ma_hoc_phan}`)}); than.appendChild(h);
  });
  const trong = el("tr", "trong"); trong.id = "dk-khong-co"; trong.appendChild(Object.assign(el("td", null, "Không có lớp nào khớp. Bạn thử từ khác hoặc bỏ ô lọc."), {colSpan: 7})); than.appendChild(trong);
  capNhatBang();
}
function boLop(m) { chon.delete(m); if (doiTu.has(m)) { boDk.delete(doiTu.get(m)); doiTu.delete(m); } }            // bỏ nhóm mới thì nhóm đã đăng ký được giữ lại như cũ
const khongDau = (s) => s.toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/đ/g, "d");
function xet(x) {                                          // {loai: co | huy | chon | duoc | khong, chu}: tình trạng của một lớp so với những gì đang giữ và đang chọn
  const cua = daDk.some(y => y.ma_lop === x.ma_lop), bo = boDk.has(x.ma_lop), giu = conGiu();
  if (cua && !bo) return {loai: "co", chu: "Đã đăng ký"};
  let vuong = ""; for (const y of [...giu, ...dangChon()]) { if (y.ma_hoc_phan === x.ma_hoc_phan) continue; const g = trungGio(x, y); if (g) { vuong = `Trùng ${g} với ${y.ten}`; break; } }
  if (bo) return {loai: "huy", chu: "Sẽ hủy"};
  if (chon.has(x.ma_lop)) return {loai: "chon", chu: "Sẽ đăng ký"};
  if (x.dong) return {loai: "khong", chu: "Lớp đang đóng"};
  if (x.con <= 0) return {loai: "khong", chu: "Hết chỗ"};
  if (vuong) return {loai: "khong", chu: vuong};
  const cung = giu.find(y => y.ma_hoc_phan === x.ma_hoc_phan);
  return {loai: "duoc", chu: `Còn ${x.con} chỗ` + (cung ? `. Chọn là đổi từ ${cung.nhan}` : ""), it: x.con <= 3};
}
function tich(x, bat) {
  baoDk(); maGui = null;
  const cu = dangChon().find(y => y.ma_hoc_phan === x.ma_hoc_phan && y.ma_lop !== x.ma_lop);     // mỗi môn một lớp: chọn nhóm khác là đổi nhóm
  if (daDk.some(y => y.ma_lop === x.ma_lop)) { 
    if (!bat) boDk.add(x.ma_lop);
    else {                                                 // giữ lại môn cũ thì các môn mới trùng giờ với nó phải nhường chỗ
      const nhuong = dangChon().filter(y => y.ma_hoc_phan === x.ma_hoc_phan || trungGio(x, y)); boDk.delete(x.ma_lop); nhuong.forEach(y => boLop(y.ma_lop));
      if (nhuong.length) bao(`Đã giữ ${x.ten} và bỏ chọn ${nhuong.map(y => y.ten + ", " + y.nhan).join("; ")}`);
    }
  }
  else if (!bat) boLop(x.ma_lop);
  else if (chon.size >= TOI_DA_CHON) bao(`Mỗi lần chọn tối đa ${TOI_DA_CHON} lớp.`);
  else {
    if (cu) boLop(cu.ma_lop);
    const cung = conGiu().find(y => y.ma_hoc_phan === x.ma_hoc_phan); if (cung) { boDk.add(cung.ma_lop); doiTu.set(x.ma_lop, cung.ma_lop); }
    chon.add(x.ma_lop); if (cu || cung) bao(`Đã đổi ${x.ten} sang lớp ${x.nhan}`);
  }
  capNhatBang();
}
const HINH_XOA = "M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v5M14 11v5";
function nutXoa(nhan, chu, lam) {                          // chu: "Giữ lại" thì hiện chữ, không có thì hiện thùng rác
  const b = el("button", "nut-xoa" + (chu ? " giu" : ""), chu || undefined); b.type = "button"; b.setAttribute("aria-label", nhan); b.title = nhan; b.onclick = lam; if (chu) return b;
  const ns = "http://www.w3.org/2000/svg", s = document.createElementNS(ns, "svg"), p = document.createElementNS(ns, "path");
  Object.entries({viewBox: "0 0 24 24", width: 19, height: 19, fill: "none", stroke: "currentColor", "stroke-width": 1.8, "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true"}).forEach(([k, v]) => s.setAttribute(k, v));
  p.setAttribute("d", HINH_XOA); s.appendChild(p); b.appendChild(s); return b;
}
const tenNut = () => !boDk.size ? "Xác nhận đăng ký" : !chon.size ? `Xác nhận hủy ${boDk.size} môn` : "Xác nhận thay đổi";
function capNhatBang() {
  const tim = khongDau($("dk-tim").value.trim()), chiDuoc = $("dk-chi-duoc").checked; let thay = 0;
  dk.lop.forEach(x => {
    const r = hang.get(x.ma_lop), tt = xet(x), hien = r.tim.includes(tim) && (!chiDuoc || tt.loai !== "khong");
    r.h.className = tt.loai; r.h.hidden = !hien; thay += hien;
    r.o.checked = tt.loai === "chon" || tt.loai === "co"; r.o.disabled = !dk.dot_mo || tt.loai === "khong";
    r.tt.textContent = tt.chu; r.tt.classList.toggle("it", !!tt.it);
  });
  $("dk-khong-co").hidden = thay > 0; $("dk-dem").textContent = thay === dk.lop.length ? `${thay} lớp` : `${thay}/${dk.lop.length} lớp`;
  const giu = conGiu(), moi = dangChon(), bo = daDk.filter(x => boDk.has(x.ma_lop)), than = $("dk-chon"); than.replaceChildren();
  const nhom = (ten, ds, loai) => {
    if (!ds.length) return; than.appendChild(el("h4", null, `${ten} (${ds.length} môn, ${tongTc(ds)} TC)`));
    ds.forEach(x => {
      const h = el("div", "hang " + loai), chu = el("div"), goc = lopTheoMa(x.ma_lop) || x; chu.append(el("b", null, x.ten), el("span", null, `${x.nhan}, ${x.tc} TC. ` + (x.buoi.map(([t, a, b]) => `${tenThu(t)} ${tenTiet(a, b)}`).join("; ") || "Chưa có lịch"))); h.appendChild(chu);
      const lam = (bat) => () => { tich(goc, bat); $("tt-chon").focus(); };
      if (dk.dot_mo) h.appendChild(loai === "huy" ? nutXoa(`Giữ lại ${x.ten}`, "Giữ lại", lam(true)) : nutXoa(loai === "co" ? `Bỏ tích ${x.ten} để hủy` : `Bỏ chọn ${x.ten}`, "", lam(false)));
      than.appendChild(h);
    });
  };
  nhom("Sẽ hủy", bo, "huy"); nhom("Sẽ đăng ký", moi, "chon"); nhom("Đã đăng ký", giu, "co");
  if (!than.children.length) than.appendChild(el("p", "trong", "Chưa có môn nào. Tích ô ở bảng môn học đang mở để chọn."));
  const doi = moi.length + bo.length > 0, y = []; if (moi.length) y.push(`đăng ký thêm ${moi.length} môn`); if (bo.length) y.push(`hủy ${bo.length} môn`);
  $("dk-tong").textContent = doi ? `Sau khi xác nhận: ${giu.length + moi.length} môn, ${tongTc(giu) + tongTc(moi)} TC` : `Đã đăng ký ${daDk.length} môn, ${tongTc(daDk)} TC`;
  $("dk-doi").textContent = !dk.dot_mo ? "Đợt đăng ký đang đóng nên chỉ xem được." : doi ? y.join(", ").replace(/^./, c => c.toUpperCase()) + "." : "Chưa có thay đổi nào.";
  const it = bo.filter(x => (lopTheoMa(x.ma_lop) || {con: 1}).con === 0).length; $("dk-it").textContent = it ? `${it} môn chỉ còn 1 chỗ, hủy rồi khó đăng ký lại.` : "";
  $("dk-gui").textContent = tenNut(); $("dk-gui").disabled = !doi || !dk.dot_mo; $("dk-hoan-tac").hidden = !doi; $("dk-xem-kq").disabled = !daDk.length;
  const huy = $("dk-huy"), ds = huy.querySelector("ul"); huy.hidden = !daHuy.length; huy.querySelector("summary").textContent = `Đã hủy trước đây (${daHuy.length})`; ds.replaceChildren();
  daHuy.forEach(x => ds.appendChild(el("li", null, `${x.ten} (${x.nhan}), lúc ${gioDep(x.huy_luc)}` + (x.ly_do ? `. Quản trị viên hủy: ${x.ly_do}` : "")))); if (daHuy.some(x => x.ly_do)) huy.open = true;
}
const gioDep = (s) => { const m = /^(\d+)-(\d+)-(\d+)T(\d+:\d+)/.exec(s || ""); return m ? `${m[4]} ngày ${m[3]}/${m[2]}/${m[1]}` : ""; };
$("dk-hoan-tac").onclick = () => { boChon(); baoDk(); capNhatBang(); $("tt-chon").focus(); };
$("dk-gui").onclick = async () => {
  const nut = $("dk-gui"); if (nut.disabled) return; nut.disabled = true; nut.textContent = "Đang ghi nhận…"; maGui = maGui || maYeuCau(); luotCho++; clearTimeout(henCho);
  try {
    const r = await goi("/dang-ky/xac-nhan", {lop: [...chon], huy: [...boDk], ma_yeu_cau: maGui});
    if (r.ok) {
      const p = await r.json(), y = []; boChon();
      if (p.lop.length) y.push(`Đã đăng ký ${p.lop.length} môn, ${p.tong_tc} TC. Mã phiếu ${p.phieu}.`); if (p.da_huy.length) y.push(`Đã hủy ${p.da_huy.length} môn: ${p.da_huy.map(x => x.ten).join(", ")}.`);
      if (await taiDk()) { dungBang(); baoDk(y.join(" "), null, "tot"); } datTraLoiNhanh([]); document.querySelectorAll("#trang-dk .cuon").forEach(x => { x.scrollTop = 0; }); $("trang-dk").scrollTop = 0;
      document.querySelectorAll(".the button").forEach(b => { b.disabled = true; });
      if (!document.querySelector(".dau-trang")) themBot(y.join(" ") + (daDk.length ? " Bạn xem hoặc in phiếu ở mục “Kết quả đăng ký”." : ""));
    } else if (r.status === 401) { quenDangNhap(); hienDangNhap(() => moDangKy(false), "Phiên đăng nhập đã hết. Bạn đăng nhập lại rồi bấm xác nhận nhé."); }
    else {                                                 // máy vừa soát lại và thấy thay đổi (hết chỗ, trùng, đợt đóng): chưa ghi gì, bỏ tích lớp hỏng và nói rõ lý do
      const k = await r.json(), hong = (k.lop || []).filter(x => x.trang_thai === "khong"), dinhHuy = boDk.size; maGui = null; hong.forEach(x => { chon.delete(x.ma_lop); doiTu.delete(x.ma_lop); });
      if (hong.length) { boDk = new Set(); doiTu = new Map(); }                                              // môn mới không vào được thì không để sinh viên lỡ tay hủy luôn môn cũ
      if (await taiDk()) dungBang();
      baoDk(hong.length ? "Chưa ghi nhận thay đổi nào. Mình đã bỏ tích các lớp dưới đây" + (dinhHuy ? " và giữ lại các môn bạn định hủy" : "") + ", bạn xem lại rồi bấm xác nhận lần nữa." : typeof k.detail === "string" ? k.detail : "Chưa ghi nhận được, bạn thử lại nhé.", hong.map(x => `${x.ten} (${x.nhan}): ${x.ly_do}`));
    }
  } catch (e) { baoDk("Mất kết nối trong lúc gửi. Bấm lại sẽ không bị ghi nhận hai lần."); }                 // cùng mã yêu cầu: máy chủ trả lại đúng phiếu cũ
  capNhatBang(); hen();
};
$("dk-tim").oninput = $("dk-chi-duoc").onchange = capNhatBang;
$("mo-dk").onclick = () => moDangKy(false);

/* ---------- phiếu kết quả ---------- */
let kq = null;
async function moKetQua(ghi = true) {
  if (!nguoi) return hienDangNhap(() => moKetQua());
  try {
    const r = await lay("/dang-ky/ket-qua");
    if (r.status === 401) { quenDangNhap(); return hienDangNhap(() => moKetQua(), "Phiên đăng nhập đã hết. Bạn đăng nhập lại nhé."); }
    if (!r.ok) return bao(await loiTu(r, "Chưa mở được kết quả đăng ký."));
    kq = await r.json(); veKetQua(true); doiTrang("kq", ghi);
  } catch (e) { bao(KHONG_NOI_DUOC); }
}
function veKetQua(phieu) {
  $("kq-phieu").setAttribute("aria-selected", phieu); $("kq-luoi").setAttribute("aria-selected", !phieu);
  const co = kq.lop.length > 0; $("kq-in").disabled = !co || !phieu; $("kq-word").disabled = !co;
  $("kq-phu").textContent = co ? `${kq.lop.length} môn, ${kq.tong_tc} TC` : "Bạn chưa đăng ký môn nào.";
  $("kq-than").replaceChildren(phieu ? toGiay(kq) : veTkb(kq.lop.filter(x => x.buoi.length).map(x => ({ten: x.ten, ma: x.nhan, buoi: x.buoi.map(b => ({thu: b[0], a: b[1], b: b[2]}))}))));
}
function toGiay(d) {
  const t = el("div", "to-giay"), hai = (cls, a, b) => { const h = el("div", "hai " + (cls || "")); h.append(a, b); return h; }, khoi = (...ds) => { const k = el("div"); k.append(...ds); return k; };
  t.appendChild(hai("", khoi(el("b", null, "HỆ THỐNG ĐĂNG KÝ HỌC"), el("p", null, "Cho sinh viên BCSE")), khoi(el("b", null, "ĐỒ ÁN MÔN HỌC"), el("p", null, "Tương tác người và máy"))));
  const [n, th, ng] = d.ngay.split("-").map(Number); t.append(el("h2", null, "KẾT QUẢ ĐĂNG KÝ MÔN HỌC"), el("p", "giua", d.hoc_ky), el("p", "giua", `Ngày ${ng} tháng ${th} năm ${n}`));
  const tt = el("dl"), s = d.ho_so; [["Họ và tên", d.ho_ten], ["Mã sinh viên", s.ma_sv], ["Chương trình đào tạo", s.chuong_trinh], ["Ngày sinh", s.ngay_sinh], ["Khóa", s.khoa], ["Mã phiếu", d.phieu.join(", ")]].forEach(([a, b]) => tt.append(el("dt", null, a), el("dd", null, b || ""))); t.appendChild(tt);
  const b = el("table"), dau = el("tr"), nhieu = (ds) => { const o = el("td", "so"); ds.forEach(x => o.appendChild(el("span", null, x))); return o; };
  ["STT", "Mã môn học", "Môn học", "Số tín chỉ", "Trạng thái", "Lớp môn học", "Thứ", "Tiết", "Giảng đường"].forEach(x => dau.appendChild(el("th", null, x))); const th1 = el("thead"); th1.appendChild(dau); const than = el("tbody"); b.append(th1, than);
  d.lop.forEach((x, i) => { const h = el("tr"); h.append(el("td", "so", i + 1), el("td", null, x.ma_hoc_phan), el("td", null, x.ten), el("td", "so", x.tc), el("td", null, "Đã đăng ký"), el("td", null, x.nhan), nhieu(x.buoi.map(b => b[0] === 8 ? "CN" : "T" + b[0])), nhieu(x.buoi.map(b => b[2] > b[1] ? `${b[1]}–${b[2]}` : b[1])), nhieu(x.phong)); than.appendChild(h); });
  const tong = el("tr"); tong.append(Object.assign(el("th", null, "Tổng"), {colSpan: 3}), el("th", null, d.tong_tc), Object.assign(el("td"), {colSpan: 5})); than.appendChild(tong); t.appendChild(b);
  t.appendChild(hai("ky", khoi(el("b", null, "SINH VIÊN"), el("i", null, "(Ký và ghi rõ họ tên)"), el("p", "ten", d.ho_ten)), khoi(el("b", null, "GHI CHÚ"), el("i", null, "Phiếu ghi các môn sinh viên đã tự xác nhận."), el("i", null, "Đối chiếu bằng mã phiếu ở trên."))));
  return t;
}
$("mo-kq").onclick = $("dk-xem-kq").onclick = () => moKetQua();
$("kq-phieu").onclick = () => veKetQua(true); $("kq-luoi").onclick = () => veKetQua(false);
$("kq-in").onclick = () => window.print();
$("kq-word").onclick = async () => {
  const nut = $("kq-word"); nut.disabled = true;
  try {
    const r = await lay("/dang-ky/word");
    if (!r.ok) bao(await loiTu(r, "Chưa xuất được file Word."));
    else { const a = el("a"); a.href = URL.createObjectURL(await r.blob()); a.download = `Ket_qua_dang_ky_${nguoi.ten}.docx`; document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 10000); bao("Đã tải file Word về máy."); }
  } catch (e) { bao(KHONG_NOI_DUOC); }
  nut.disabled = false;
};
hienTaiKhoan(); kiemTraDangNhap();
