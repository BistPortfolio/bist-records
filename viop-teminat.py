"""
Takasbank SPAN risk parametreleri -> Borsaİstanbul / ViopTeminatları
Kaynak : https://wwwdata.takasbank.com.tr/pardosya/Prod/  (en yeni klasörün en yeni zip dosyası, XML)
Yazma  : B1 = veri yayın tarih/saati, 2. satır başlıklar (elle), veriler 3. satırdan itibaren A:L
Zaman  : viop-teminat.yml (01:40, 04:30 ve 08:15-18:15 arası saat başı, hafta içi)
Değerler önceki yazımla aynıysa tabloya yazılmaz. Elle çalıştırmada ZORLA=true ile atlanır.
Teminat: tek sözleşme için risk dizisinin (16 senaryo) en kötü zararı (Takasbank taban teminatı).
"""
import hashlib
import io
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime
from urllib.parse import urljoin

import requests

import ortak

KAYNAK = SEKME = "ViopTeminatları"
KOK = "https://wwwdata.takasbank.com.tr/pardosya/Prod/"
ILK_SATIR = 3
AYLAR = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz",
         "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık"]
TESLIM = {"DELIV": "Fiziki teslim", "CASH": "Nakit uzlaşma"}
UA = {"User-Agent": "Mozilla/5.0 (BistPortfoy veri hatti)"}

# IIS dizin listesi satırı: "Friday, November 27, 2026  8:30 PM   1753245 <A HREF="...">"
LISTE_SATIRI = re.compile(
    r'(\w+day, \w+ \d{1,2}, \d{4})\s+(\d{1,2}:\d{2}\s*[AP]M)\s+(?:&lt;dir&gt;|<dir>|\d+)\s*<A HREF="([^"]+)"',
    re.I)


def liste_oku(url):
    """Dizindeki bağlantıları (zaman, adres) olarak döndürür; zaman okunamazsa None."""
    r = requests.get(url, headers=UA, timeout=60)
    r.raise_for_status()
    metin = r.content.decode("utf-8", "replace")
    sonuc = []
    for gun, saat, href in LISTE_SATIRI.findall(metin):
        tam = urljoin(url, href)
        if not tam.startswith(url) or tam == url:
            continue
        try:
            z = datetime.strptime(" ".join(gun.split()) + " " + saat.upper().replace(" ", ""),
                                  "%A, %B %d, %Y %I:%M%p")
        except ValueError:
            z = None
        sonuc.append((z, tam))
    if not sonuc:   # zaman bilgisi okunamadıysa yalnızca bağlantıları al
        for href in re.findall(r'href\s*=\s*["\']([^"\']+)["\']', metin, re.I):
            tam = urljoin(url, href)
            if tam.startswith(url) and tam != url:
                sonuc.append((None, tam))
    return sonuc


def en_yeni_zip(kok=KOK):
    """En yeni (adı en büyük) tarih klasörü içindeki, zamanı en yeni zip dosyası."""
    klasorler = [b for _, b in liste_oku(kok) if b.endswith("/")]
    if not klasorler:
        raise RuntimeError("Tarih klasörü bulunamadı: " + kok)
    klasor = sorted(klasorler)[-1]
    zipler = [(z, b) for z, b in liste_oku(klasor) if b.lower().endswith(".zip")]
    if not zipler:
        raise RuntimeError("Klasörde zip dosyası yok: " + klasor)
    if all(z is not None for z, _ in zipler):
        return max(zipler, key=lambda x: x[0])[1]
    return sorted(b for _, b in zipler)[-1]


def sayi(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return ""


def hazirla(ham):
    """(yayın tarih/saat metni, matris). Satır: A:L, ürün koduna ve vadeye göre sıralı."""
    z = zipfile.ZipFile(io.BytesIO(ham))
    adlar = [n for n in z.namelist() if not n.endswith("/")]
    if not adlar:
        raise ValueError("Zip boş.")
    yayin, satirlar = "", []
    with z.open(adlar[0]) as f:
        for _, el in ET.iterparse(f, events=("end",)):
            if el.tag == "created" and not yayin:
                yayin = (el.text or "").strip()
            elif el.tag == "futPf":
                kod = el.findtext("pfCode") or ""
                if not kod.endswith("_C"):                 # _C: Viop bülteninde olmayan nakit/ödünç serileri
                    ad = el.findtext("name") or ""
                    para = el.findtext("currency") or ""
                    teslim = TESLIM.get(el.findtext("setlMeth"), el.findtext("setlMeth") or "")
                    for fu in el.findall("fut"):
                        vade = datetime.strptime(fu.findtext("pe"), "%Y%m%d").date()
                        fiyat, cvf = sayi(fu.findtext("p")), sayi(fu.findtext("cvf"))
                        sr, ra = fu.find("scanRate"), fu.find("ra")
                        tarama = sayi(sr.findtext("priceScanPct")) if sr is not None else ""
                        a = [float(x.text) for x in ra.findall("a")] if ra is not None else []
                        uzun = max(-x for x in a) if a else ""
                        kisa = max(a) if a else ""
                        deger = round(fiyat * cvf, 6) if fiyat != "" and cvf != "" else ""
                        satirlar.append((kod, vade, [kod, ad, vade.strftime("%d.%m.%Y"),
                                                     AYLAR[vade.month - 1], fiyat, cvf, deger,
                                                     tarama, uzun, kisa, para, teslim]))
                el.clear()
            elif el.tag.endswith("Pf"):
                el.clear()
    if not satirlar:
        raise ValueError("Dosyada vadeli sözleşme bulunamadı.")
    satirlar.sort(key=lambda x: (x[0], x[1]))
    matris = [x[2] for x in satirlar]
    if re.fullmatch(r"\d{12}", yayin):
        metin = "%s.%s.%s %s:%s" % (yayin[6:8], yayin[4:6], yayin[0:4], yayin[8:10], yayin[10:12])
    else:
        metin = yayin or "-"
    return metin, matris


def ozet(matris):
    return hashlib.sha1(json.dumps(matris, ensure_ascii=False).encode("utf-8")).hexdigest()[:12]


def main():
    zorla = os.environ.get("ZORLA", "").lower() == "true"
    tablo = ortak.baglan()
    try:
        zip_url = en_yeni_zip()
        print("İncelenen dosya:", zip_url)
        r = requests.get(zip_url, headers=UA, timeout=180)
        if r.status_code != 200:
            raise RuntimeError("İndirme hatası: HTTP %d" % r.status_code)
        yayin, matris = hazirla(r.content)
        kod = ozet(matris)
        onceki = ortak.durum_oku(tablo, KAYNAK)
        if not zorla and len(onceki) > 4 and ("ozet:" + kod) in onceki[4]:
            ortak.durum_yaz(tablo, KAYNAK, "değişiklik yok, yayın %s, ozet:%s" % (yayin, kod), len(matris), True)
            print("Değerler önceki yazımla aynı, tabloya yazılmadı.")
            return 0
        ws = ortak.sayfa_getir(tablo, SEKME)
        ortak.tablo_yaz(ws, matris, ILK_SATIR)
        ws.update(values=[[yayin]], range_name="B1", value_input_option="RAW")
        ortak.durum_yaz(tablo, KAYNAK, "tamam, yayın %s, ozet:%s" % (yayin, kod), len(matris), True)
        print("%d satır yazıldı. Yayın: %s" % (len(matris), yayin))
    except Exception as e:
        ortak.durum_yaz(tablo, KAYNAK, "HATA: %s" % e)
        raise
    return 0


if __name__ == "__main__":
    sys.exit(main())
