"""Sinh câu giải thích tiếng Việt từ các bản ghi KetQua (XAI)."""
import re
from typing import List

from backend.tu_van.luat import CANH_BAO, DAT, VI_PHAM, KetQua, hop_le


def ten_thu(thu: int) -> str:
    return "Chủ nhật" if thu == 8 else f"thứ {thu}"


def ten_tiet(a: int, b: int) -> str:
    return f"tiết {a}" if a == b else f"tiết {a}–{b}"


def nhan_lop(ma_hoc_phan: str, nhom: str, ma_lop: str) -> str:
    """Nhãn ngắn của một lớp: mã môn theo PDF + nhóm. Nhãn khóa/ngành trong mã lớp gốc bị bỏ đi.
    Giáo dục thể chất dùng mã PES vì mỗi mã là một môn thể thao khác nhau; lớp ghi mã cũ trên hệ thống
    đăng ký thì ghi chú thêm để sinh viên tìm đúng lớp."""
    dau = ma_lop.split()[0] if ma_lop else ma_hoc_phan
    if ma_hoc_phan == "GDTC00":
        return f"{dau}, nhóm {nhom}"
    nhan = f"{ma_hoc_phan}, nhóm {nhom}"
    if dau != ma_hoc_phan and re.match(r"^[A-Z]{2,4}\d{4}$", dau):
        nhan += f"; hệ thống đăng ký ghi mã {dau}"
    return nhan


def ten_lop(l: dict) -> str:
    return f"{l['ten_mon']} ({nhan_lop(l['ma_hoc_phan'], l['nhom'], l['ma_lop'])})"


def viet(k: KetQua) -> str:
    """Một câu giải thích cho một bản ghi."""
    c = k.bang_chung
    if k.ma_quy_tac == "RB-01" and k.ket_qua == VI_PHAM:
        chi_tiet = "; ".join(
            f"{ten_thu(b['thu'])}, {ten_tiet(*b['tiet_a'])}" if b["tiet_a"] == b["tiet_b"] else
            f"{ten_thu(b['thu'])}, {ten_tiet(*b['tiet_a'])} và {ten_tiet(*b['tiet_b'])} (trùng {ten_tiet(*b['tiet_giao'])})"
            for b in c["buoi_trung"])
        return (f"Trùng lịch: {ten_lop(c['lop_a'])} và {ten_lop(c['lop_b'])} cùng học vào {chi_tiet}. "
                f"Bạn cần chọn lớp khác cho một trong hai môn.")
    if k.ma_quy_tac == "RB-01":
        return f"Không có lớp nào trùng lịch (đã kiểm tra {c['so_cap_da_kiem_tra']} cặp lớp)."
    if k.ma_quy_tac == "RB-02" and k.ket_qua == VI_PHAM:
        return (f"Lớp đã đầy: {ten_lop(c['lop'])} có {c['da_dang_ky']}/{c['si_so_toi_da']} sinh viên. "
                f"Bạn nên chọn nhóm khác của môn này.")
    if k.ma_quy_tac == "RB-02":
        return "Tất cả các lớp đã chọn đều còn chỗ trống."
    if k.ma_quy_tac == "CB-01":
        return (f"Lưu ý: {ten_lop(c['lop'])} chỉ còn 1 chỗ ({c['da_dang_ky']}/{c['si_so_toi_da']}), "
                f"bạn nên đăng ký sớm.")
    if k.ma_quy_tac == "CB-02":
        return (f"Số liệu sĩ số của {ten_lop(c['lop'])} có thể chưa chính xác, "
                f"bạn nên kiểm tra lại trên hệ thống đăng ký chính thức.")
    if k.ma_quy_tac == "CB-03":
        ds = ", ".join(ten_lop(x) for x in c["cac_lop"])
        return f"Bạn đã chọn hai lớp của cùng một môn ({ds}). Thông thường mỗi môn chỉ cần học một lớp."
    if k.ma_quy_tac == "DL-01":
        return f"Không tìm thấy lớp có mã “{c['ma_lop']}” trong dữ liệu lớp mở kỳ này. Bạn kiểm tra lại mã lớp nhé."
    return "Không có giải thích cho quy tắc này."


def tra_loi(ket_qua: List[KetQua]) -> str:
    """Câu trả lời tổng hợp cho sinh viên: kết luận trước, rồi từng lý do."""
    vp = [k for k in ket_qua if k.ket_qua == VI_PHAM]
    cb = [k for k in ket_qua if k.ket_qua == CANH_BAO]
    dong = []
    if hop_le(ket_qua):
        dong.append("Lựa chọn của bạn hợp lệ: không trùng lịch và các lớp đều còn chỗ.")
    else:
        dong.append(f"Lựa chọn của bạn có {len(vp)} vấn đề cần sửa:")
        dong += [f"- {viet(k)}" for k in vp]
    if cb:
        dong.append("Cần lưu ý:")
        sap_het = {k.bang_chung["lop"]["ma_lop"] for k in cb if k.ma_quy_tac == "CB-01"}
        for k in cb:
            if k.ma_quy_tac == "CB-02" and k.bang_chung["lop"]["ma_lop"] in sap_het:
                continue                      # đã gộp vào dòng "chỉ còn 1 chỗ" của cùng lớp, tránh lặp
            cau = viet(k)
            if k.ma_quy_tac == "CB-01" and any(x.ma_quy_tac == "CB-02" and x.bang_chung["lop"]["ma_lop"] ==
                                               k.bang_chung["lop"]["ma_lop"] for x in cb):
                cau += " Số liệu sĩ số này có thể chưa chính xác, hãy kiểm tra lại trên hệ thống đăng ký chính thức."
            dong.append(f"- {cau}")
    return "\n".join(dong)


def mon_khong_co_lop(thong_bao: str) -> str:
    return thong_bao


# ---------------------------------------------------------------- tư vấn theo lộ trình (tu_van.py)
def _ten_goi(l) -> str:
    return f"{l.ten_hoc_phan} ({l.tin_chi} TC)"


def dien_giai_khong_lop(tb: str) -> str:
    """Thông báo gốc của trường ("...do đó là học phần của kì thứ 2 trong 1 năm") đọc khó hiểu nên diễn đạt lại."""
    if tb and "kì thứ 2" in tb:
        return "Kỳ này chưa mở lớp vì theo bảng lịch của trường, đây là học phần mở ở kì thứ 2 trong năm học."
    return tb


def viet_loi_khuyen(l, gon: bool = False) -> str:
    """Một câu giải thích cho một lời khuyên theo lộ trình. gon=True: bỏ phần nói về lớp mở (người gọi tự gộp)."""
    c = l.bang_chung
    if l.ma_quy_tac == "KN-01":
        cau = f"Học lại: {_ten_goi(l)}. Đây là môn bắt buộc bạn chưa đạt, bạn nên ưu tiên học lại sớm."
    elif l.ma_quy_tac == "KN-02":
        cau = (f"Học bù: {_ten_goi(l)} là môn bắt buộc của học kỳ {c['hoc_ky_khuyen_nghi']} theo lộ trình "
               f"mà bạn chưa học, bạn nên học bù.")
    elif l.ma_quy_tac == "KN-03":
        cau = f"Theo lộ trình: {_ten_goi(l)} là môn bắt buộc của học kỳ {c['hoc_ky_khuyen_nghi']}."
    elif l.ma_quy_tac == "KN-04":
        ly_do = []
        dung_huong = bool(c["huong_sinh_vien"] and c["huong_sinh_vien"] in c["huong_mon"])
        huong_mon = "/".join(c["huong_mon"])
        if dung_huong and c["mon_cot_loi"]:
            ly_do.append(f"là môn cốt lõi (★) của hướng {c['huong_sinh_vien']} bạn đang theo")
        elif dung_huong:
            ly_do.append(f"thuộc hướng {c['huong_sinh_vien']} bạn đang theo")
        elif c["mon_cot_loi"]:
            ly_do.append(f"là môn cốt lõi (★) của hướng {huong_mon} (khác hướng bạn đang theo)" if c["huong_sinh_vien"]
                         else f"là môn cốt lõi (★) của hướng {huong_mon}")
        cau = (f"Tự chọn {c['khoi']}: {_ten_goi(l)}. Khối {c['khoi']} cần {c['tc_can_dat']} TC, bạn đã có "
               f"{c['tc_da_co']} TC, còn thiếu {c['tc_con_thieu']} TC.")
        if ly_do:
            cau += " Gợi ý vì " + " và ".join(ly_do) + "."
        if c["khoi"] == "M2":
            cau += " (Danh sách tự chọn M2 trong sơ đồ chưa đầy đủ, bạn nên đối chiếu thêm với phòng đào tạo.)"
    elif l.ma_quy_tac == "KN-05":
        cau = f"Điều kiện tốt nghiệp: {_ten_goi(l)} không tính vào 152 TC nhưng là điều kiện để tốt nghiệp."
        if c["da_qua_khung"]:
            cau += f" Bạn đã qua học kỳ khuyến nghị ({c['khung_hoc_ky'][1]}), bạn nên hoàn thành sớm."
    else:
        cau = f"{_ten_goi(l)}."
    if gon:
        pass
    elif l.lop_con_cho:
        cau += f" Kỳ này có {len(l.lop_con_cho)} lớp còn chỗ."
    elif l.thong_bao:
        cau += f" {dien_giai_khong_lop(l.thong_bao)}"
    if c.get("khuyen_nghi_hoc_truoc"):
        cau += f" Khuyến nghị học trước: {', '.join(c['khuyen_nghi_hoc_truoc'])} (không bắt buộc)."
    return cau


def _lich_cua_lop(lop) -> str:
    return "; ".join(f"{ten_thu(b.thu)} {ten_tiet(b.tiet_bd, b.tiet_kt)}" for b in sorted(lop.buoi, key=lambda x: (x.thu, x.tiet_bd)))


def phong_cua_lop(lop) -> str:
    """"phòng QG-GD3105"; hai buổi hai phòng thì ghi kèm thứ: "phòng A (thứ 4), phòng B (thứ 6)". "" khi dữ liệu chưa có phòng."""
    theo: dict = {}
    for b in sorted(lop.buoi, key=lambda x: (x.thu, x.tiet_bd)):
        if (b.phong or "").strip():
            theo.setdefault(b.phong.strip(), []).append(ten_thu(b.thu))
    ten = lambda p: p if p.lower().startswith(("phòng", "nhà")) else f"phòng {p}"
    return ", ".join(ten(p) + (f" ({' và '.join(dict.fromkeys(t))})" if len(theo) > 1 else "") for p, t in theo.items())


def tra_loi_tu_van(s, kq) -> str:
    """Câu trả lời tư vấn đầy đủ: lời khuyên theo thứ tự ưu tiên, thời khóa biểu gợi ý, các môn chưa xếp được."""
    from backend.du_lieu.models import HocPhan, LopHocPhan
    dong = [f"Bạn đang ở học kỳ {kq.hoc_ky}. Đây là gợi ý theo lộ trình (chỉ mang tính khuyến nghị, bạn quyết định):"]
    if not kq.loi_khuyen:
        dong.append("- Theo dữ liệu bạn khai báo, hiện không còn môn nào cần gợi ý thêm.")
    for i, l in enumerate(kq.loi_khuyen, 1):
        dong.append(f"{i}. {viet_loi_khuyen(l)}")
    if any(l.ma_quy_tac == "KN-04" and l.bang_chung.get("loc_theo_huong") for l in kq.loi_khuyen):
        dong.append("Với môn tự chọn M5, mình chỉ gợi ý môn thuộc hướng bạn đang theo; bạn vẫn có thể chọn môn của hướng khác "
                    "để đủ tín chỉ.")
    if kq.tkb.lop_da_xep:
        dong.append("\nThời khóa biểu gợi ý (không trùng lịch, các lớp đều còn chỗ):")
        for ma in kq.tkb.lop_da_xep:
            lop = s.get(LopHocPhan, ma)
            ten = s.get(HocPhan, lop.ma_hoc_phan).ten_hoc_phan
            dong.append(f"- {ten} ({nhan_lop(lop.ma_hoc_phan, lop.nhom, lop.ma_lop)}): {_lich_cua_lop(lop)}")
    if kq.tkb.mon_khong_xep:
        dong.append("\nChưa xếp được:")
        for m in kq.tkb.mon_khong_xep:
            ten = s.get(HocPhan, m["ma_hoc_phan"]).ten_hoc_phan
            dong.append(f"- {ten}: {m['chi_tiet']}")
    if kq.tc_lo_trinh_chuan and kq.tong_tc_xep_duoc > kq.tc_lo_trinh_chuan:
        dong.append(f"\nLưu ý: lộ trình chuẩn của kỳ này có {kq.tc_lo_trinh_chuan} TC bắt buộc, còn bạn đang được xếp "
                    f"{kq.tong_tc_xep_duoc} TC. Trường không giới hạn số tín chỉ nên bạn tự cân nhắc sức học.")
    return "\n".join(dong)
