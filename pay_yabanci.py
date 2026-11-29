"""
Yabancı Yatırımcı İşlemleri (aylık) -> Borsaİstanbul / PayYabancı
Kaynak : /datfile/specialfile?key=pay_yabanci   (zip, ör. yabanci202609.xls)
Yazma  : Pazarlar gts'de yan yana bloklara, veriler 4. satırdan itibaren:
           YILDIZ PAZAR A:H | ANA PAZAR J:Q | ALT PAZAR S:Z | YAKIN İZLEME PAZARI AB:AI
         Web tablonun ana başlığı A2'ye (birleşik A2:B2) yazılır. 1-3. satırlar elle hazırlanır.
Blok   : Pazar adı satırı bulunur; şirket satırları ilk şirket kodundan "TOPLAM" satırına kadar
         (toplam dahil), toplam yoksa sonraki pazar başlığına kadar alınır. A:H sütunları, kodlardaki .E atılır.
Pazar bulunamazsa o pazarın eski bloğuna dokunulmaz, uyarı Durum sekmesine yazılır.
Zaman  : Her ayın son iş günü 23:00 (pay-yabanci.yml). Elle çalıştırmada ZORLA=true tarih kontrolü yapmaz.
"""
import os
import re
import sys

import ortak
from gspread.utils import a1_to_rowcol, rowcol_to_a1

KAYNAK = SEKME = "PayYabancı"
URL = ortak.SITE + "/datfile/specialfile?key=pay_yabanci"
ILK_SATIR = 4
BLOK_GENISLIK = 8                                   # web tablonun A:H sütunları
PAZARLAR = [("YILDIZ PAZAR", "A"), ("ANA PAZAR", "J"),
            ("ALT PAZAR", "S"), ("YAKIN İZLEME PAZARI", "AB")]
SINIR_SONEKLERI = ("PAZAR", "PAZARI", "PLATFORMU")  # kullanılmayan pazar başlıkları da blok sınırıdır
KOD_DESENI = re.compile(r"[A-Z0-9_]+\.[A-Z]")        # THYAO.E
VERI_ARAMA_SATIRI = 8                               # pazar adından sonra ilk şirket kodu en fazla kaç satırda aranır
VARSAYILAN_ATLAMA = 3                               # kod bulunamazsa pazar adından kaç satır sonra başlanır


def tek_metin(satir):
    dolu = [str(c).strip() for c in satir if str(c).strip()]
    return dolu[0] if len(dolu) == 1 else None


def pazar_basliklari(rows):
    """{satır indeksi: anahtar} : tek hücreli ve adı PAZAR/PAZARI/PLATFORMU ile biten satırlar."""
    sonuc = {}
    for i, r in enumerate(rows):
        t = tek_metin(r)
        if t and ortak.anahtar(t).endswith(tuple(ortak.anahtar(s) for s in SINIR_SONEKLERI)):
            sonuc[i] = ortak.anahtar(t)
    return sonuc


def ana_baslik(rows):
    for r in rows[:3]:
        dolu = [str(c).strip() for c in r if str(c).strip()]
        if dolu:
            return dolu[0]
    return ""


def blok_oku(rows, ad, basliklar):
    """Pazarın bloğunu (satır listesi) döndürür; pazar adı bulunamazsa None."""
    hedef = ortak.anahtar(ad)
    bas = next((i for i, a in basliklar.items() if a == hedef), None)
    if bas is None:
        return None
    sonraki = [i for i in basliklar if i > bas]
    bitis = min(sonraki) if sonraki else len(rows)
    veri_bas = None
    for i in range(bas + 1, min(bitis, bas + 1 + VERI_ARAMA_SATIRI)):
        if KOD_DESENI.fullmatch(str(rows[i][0]).strip() if rows[i] else ""):
            veri_bas = i
            break
    if veri_bas is None:
        veri_bas = min(bas + VARSAYILAN_ATLAMA, bitis)
    blok = rows[veri_bas:bitis]
    for j, r in enumerate(blok):                    # "TOPLAM" satırı dahil, sonrası alınmaz
        if r and ortak.anahtar(str(r[0])).startswith("TOPLAM"):
            blok = blok[:j + 1]
            break
    sonuc = []
    for r in blok:
        hucreler = (list(r) + [""] * BLOK_GENISLIK)[:BLOK_GENISLIK]
        yeni = [ortak.sayi_cevir(c) for c in hucreler]
        if KOD_DESENI.fullmatch(str(hucreler[0]).strip()):
            yeni[0] = ortak.kod_temizle(hucreler[0])
        else:
            yeni[0] = str(hucreler[0]).strip()
        sonuc.append(yeni)
    return sonuc


def hazirla(ham):
    """(ana başlık, [(pazar adı, başlangıç sütunu, blok ya da None), ...])"""
    rows = ortak.satirlari_oku(ham)
    basliklar = pazar_basliklari(rows)
    bloklar = [(ad, harf, blok_oku(rows, ad, basliklar)) for ad, harf in PAZARLAR]
    return ana_baslik(rows), bloklar


def yaz(ws, baslik, bloklar):
    """Bulunan pazarların bloklarını yazar, eksikleri atlar. Dönen: (yazılan özet, uyarılar)."""
    bulunan = [b for b in bloklar if b[2] is not None]
    if not bulunan:
        raise ValueError("Hiçbir pazar başlığı bulunamadı, sekmeye dokunulmadı.")
    gerekli_satir = ILK_SATIR + max(len(b[2]) for b in bulunan) + 5
    gerekli_sutun = max(a1_to_rowcol(h + "1")[1] for _, h, _ in bloklar) + BLOK_GENISLIK
    if gerekli_satir > ws.row_count or gerekli_sutun > ws.col_count:
        ws.resize(rows=max(ws.row_count, gerekli_satir), cols=max(ws.col_count, gerekli_sutun))
    veri, temizle, ozet, uyarilar = [], [], [], []
    for ad, harf, blok in bloklar:
        if blok is None:
            uyarilar.append(ad + " bulunamadı, eski blok korundu")
            continue
        ilk = a1_to_rowcol(harf + "1")[1]
        son = ilk + BLOK_GENISLIK - 1
        if blok:
            veri.append({"range": rowcol_to_a1(ILK_SATIR, ilk), "values": blok})
        temizle.append("%s:%s" % (rowcol_to_a1(ILK_SATIR + len(blok), ilk), rowcol_to_a1(ws.row_count, son)))
        ozet.append("%s=%d" % (ad, len(blok)))
    if veri:
        ws.batch_update(veri, value_input_option="RAW")
    ws.batch_clear(temizle)                          # her bloğun altında kalan eski satırlar
    if baslik:
        ws.update(values=[[baslik]], range_name="A2", value_input_option="RAW")
    try:
        ws.columns_auto_resize(0, gerekli_sutun)
    except Exception as e:
        print("Otomatik boyutlandırma yapılamadı:", e)
    return ", ".join(ozet), uyarilar


def main():
    zorla = os.environ.get("ZORLA", "").lower() == "true"
    bugun = ortak.simdi().date()
    if not zorla and not ortak.son_is_gunu_mu_ay(bugun):
        print("Bugün ayın son iş günü değil, güncelleme yapılmadı.")
        return 0
    tablo = ortak.baglan()
    try:
        ham = ortak.indir(URL)
        if ham is None:
            raise RuntimeError("Dosya bulunamadı (404): " + URL)
        baslik, bloklar = hazirla(ham)
        ozet, uyarilar = yaz(ortak.sayfa_getir(tablo, SEKME), baslik, bloklar)
        mesaj = "tamam, " + ozet + ("; UYARI: " + "; ".join(uyarilar) if uyarilar else "")
        ortak.durum_yaz(tablo, KAYNAK, mesaj, sum(len(b[2]) for b in bloklar if b[2]), True)
        print(mesaj)
    except Exception as e:
        ortak.durum_yaz(tablo, KAYNAK, "HATA: %s" % e)
        raise
    return 0


if __name__ == "__main__":
    sys.exit(main())
