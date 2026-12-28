"""Phiếu kết quả đăng ký dạng Word (.docx), tạo bằng thư viện chuẩn của Python nên không phải cài thêm gì.

Phiếu ghi tên hệ thống và tên đồ án, không dùng quốc hiệu, tên trường hay ô xác nhận của phòng đào tạo, để không bị nhầm với giấy tờ thật của trường."""
from __future__ import annotations

import io
import zipfile
from xml.sax.saxutils import escape

from backend.tu_van.giai_thich import ten_thu

COT = (("STT", 700), ("Mã môn học", 1500), ("Môn học", 4300), ("Số tín chỉ", 900), ("Trạng thái", 1500), ("Lớp môn học", 2300), ("Thứ", 900), ("Tiết", 900), ("Giảng đường", 1900))
_W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
_DAU = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
_LOAI = "application/vnd.openxmlformats-officedocument.wordprocessingml."
_QH = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"

_KHUNG = {
    "[Content_Types].xml": f'{_DAU}<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                           f'<Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="{_LOAI}document.main+xml"/>'
                           f'<Override PartName="/word/styles.xml" ContentType="{_LOAI}styles+xml"/><Override PartName="/word/footer1.xml" ContentType="{_LOAI}footer+xml"/></Types>',
    "_rels/.rels": f'{_DAU}<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="{_QH}/officeDocument" Target="word/document.xml"/></Relationships>',
    "word/_rels/document.xml.rels": f'{_DAU}<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="{_QH}/styles" Target="styles.xml"/>'
                                    f'<Relationship Id="rId2" Type="{_QH}/footer" Target="footer1.xml"/></Relationships>',
    "word/styles.xml": f'{_DAU}<w:styles {_W}><w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman" w:eastAsia="Times New Roman" w:cs="Times New Roman"/>'
                       '<w:sz w:val="24"/><w:szCs w:val="24"/><w:lang w:val="vi-VN"/></w:rPr></w:rPrDefault><w:pPrDefault><w:pPr><w:spacing w:after="0" w:line="259" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>'
                       '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style></w:styles>',
}


def _chu(s, dam: bool = False, nghieng: bool = False, co: int = 0) -> str:
    kieu = "<w:b/>" * dam + "<w:i/>" * nghieng + (f'<w:sz w:val="{co * 2}"/><w:szCs w:val="{co * 2}"/>' if co else "")
    # bỏ ký tự điều khiển mà XML không cho phép
    s = "".join(c for c in str(s) if c >= " " or c == "\t")
    return f'<w:r>{f"<w:rPr>{kieu}</w:rPr>" if kieu else ""}<w:t xml:space="preserve">{escape(s)}</w:t></w:r>'


def _doan(*chu: str, giua: bool = False, truoc: int = 0, sau: int = 0) -> str:
    cach = f'<w:spacing w:before="{truoc}" w:after="{sau}"/>' if truoc or sau else ""
    return f'<w:p><w:pPr>{cach}{"<w:jc w:val=" + chr(34) + "center" + chr(34) + "/>" if giua else ""}</w:pPr>{"".join(chu)}</w:p>'


def _o(rong: int, *doan: str, gop: int = 1, tren: bool = False) -> str:
    return f'<w:tc><w:tcPr><w:tcW w:w="{rong}" w:type="dxa"/>{f"<w:gridSpan w:val={chr(34)}{gop}{chr(34)}/>" if gop > 1 else ""}<w:vAlign w:val="{"top" if tren else "center"}"/></w:tcPr>{"".join(doan)}</w:tc>'


def _bang(rong: list, hang: list, vien: bool) -> str:
    net = "".join(f'<w:{c} w:val="{"single" if vien else "nil"}"' + (' w:sz="4" w:space="0" w:color="000000"/>' if vien else "/>") for c in ("top", "left", "bottom", "right", "insideH", "insideV"))
    return (f'<w:tbl><w:tblPr><w:tblW w:w="{sum(rong)}" w:type="dxa"/><w:jc w:val="center"/><w:tblBorders>{net}</w:tblBorders><w:tblLayout w:type="fixed"/>'
            f'<w:tblCellMar><w:left w:w="80" w:type="dxa"/><w:right w:w="80" w:type="dxa"/></w:tblCellMar></w:tblPr><w:tblGrid>{"".join(f"<w:gridCol w:w={chr(34)}{r}{chr(34)}/>" for r in rong)}</w:tblGrid>{"".join(hang)}</w:tbl>')


def _hang(*o: str, dau: bool = False) -> str:
    return f'<w:tr><w:trPr><w:cantSplit/>{"<w:tblHeader/>" * dau}</w:trPr>{"".join(o)}</w:tr>'


def _ngay(iso: str) -> str:
    n, t, d = iso.split("-")
    return f"Ngày {int(d)} tháng {int(t)} năm {n}"


def phieu_word(d: dict) -> bytes:
    """d: kết quả của KhoDangKy.ket_qua()."""
    rong, tong = [r for _, r in COT], sum(r for _, r in COT)
    nua, hs = tong // 2, d["ho_so"]
    dau = _bang([nua, nua], [_hang(_o(nua, _doan(_chu("HỆ THỐNG ĐĂNG KÝ HỌC", dam=True), giua=True), _doan(_chu("Cho sinh viên BCSE"), giua=True)),
                                   _o(nua, _doan(_chu("ĐỒ ÁN MÔN HỌC", dam=True), giua=True), _doan(_chu("Tương tác người và máy"), giua=True)))], vien=False)
    tt = [2300, 5000, 1900, tong - 9200]
    muc = (("Họ và tên", d["ho_ten"], "Mã sinh viên", hs.get("ma_sv", "")), ("Chương trình đào tạo", hs.get("chuong_trinh", ""), "Ngày sinh", hs.get("ngay_sinh", "")),
           ("Khóa", hs.get("khoa", ""), "Mã phiếu", ", ".join(d["phieu"])))
    thong_tin = _bang(tt, [_hang(*(_o(tt[i], _doan(_chu(v, dam=i % 2 == 1))) for i, v in enumerate(m))) for m in muc], vien=False)
    hang = [_hang(*(_o(r, _doan(_chu(t, dam=True), giua=True)) for t, r in COT), dau=True)]
    for i, x in enumerate(d["lop"], 1):
        buoi = x["buoi"] or [None]
        thu = [ten_thu(b[0]).capitalize().replace("Thứ ", "T") if b else "" for b in buoi]
        tiet = [(f"{b[1]}–{b[2]}" if b[2] > b[1] else str(b[1])) if b else "" for b in buoi]
        phong = x["phong"] or [""]
        cot = ([str(i)], [x["ma_hoc_phan"]], [x["ten"]], [str(x["tc"])], ["Đã đăng ký"], [x["nhan"]], thu, tiet, phong)
        hang.append(_hang(*(_o(r, *(_doan(_chu(v), giua=k not in (1, 2, 4, 5)) for v in o)) for k, (o, r) in enumerate(zip(cot, rong)))))
    hang.append(_hang(_o(sum(rong[:3]), _doan(_chu("Tổng", dam=True), giua=True), gop=3), _o(rong[3], _doan(_chu(d["tong_tc"], dam=True), giua=True)), _o(sum(rong[4:]), _doan(_chu("")), gop=5)))
    ky = _bang([nua, nua], [_hang(_o(nua, _doan(_chu("SINH VIÊN", dam=True), giua=True), _doan(_chu("(Ký và ghi rõ họ tên)", nghieng=True), giua=True), _doan(_chu(d["ho_ten"], dam=True), giua=True, truoc=1100), tren=True),
                                  _o(nua, _doan(_chu("GHI CHÚ", dam=True), giua=True), _doan(_chu("Phiếu ghi các môn sinh viên đã tự xác nhận.", nghieng=True), giua=True),
                                     _doan(_chu("Đối chiếu bằng mã phiếu ở trên.", nghieng=True), giua=True), tren=True))], vien=False)
    than = "".join((dau, _doan(_chu("KẾT QUẢ ĐĂNG KÝ MÔN HỌC", dam=True, co=15), giua=True, truoc=360), _doan(_chu(d["hoc_ky"], dam=True, co=13), giua=True), _doan(_chu(_ngay(d["ngay"]), dam=True), giua=True, sau=240),
                    thong_tin, _doan(sau=120), _bang(rong, hang, vien=True), _doan(sau=240), ky, _doan()))
    tai_lieu = (f'{_DAU}<w:document {_W} xmlns:r="{_QH}"><w:body>{than}<w:sectPr><w:footerReference w:type="default" r:id="rId2"/><w:pgSz w:w="16838" w:h="11906" w:orient="landscape"/>'
                '<w:pgMar w:top="1000" w:right="960" w:bottom="900" w:left="960" w:header="500" w:footer="500" w:gutter="0"/></w:sectPr></w:body></w:document>')
    chan = f'{_DAU}<w:ftr {_W}>{_doan(_chu("Hệ thống đăng ký học cho sinh viên BCSE. Đồ án môn Tương tác người và máy.", nghieng=True, co=10), giua=True)}</w:ftr>'
    ra = io.BytesIO()
    with zipfile.ZipFile(ra, "w", zipfile.ZIP_DEFLATED) as z:
        for ten, nd in {**_KHUNG, "word/document.xml": tai_lieu, "word/footer1.xml": chan}.items():
            z.writestr(ten, nd)
    return ra.getvalue()
