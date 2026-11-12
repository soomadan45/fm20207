"""Yapay zeka kulupleri icin gercekci, tekrar etmeyen kulup adlari (deterministik)."""
import random

TR_CITIES = ["Adana", "Ankara", "Antalya", "Aydın", "Balıkesir", "Bursa", "Denizli", "Diyarbakır", "Edirne", "Elazığ",
             "Erzurum", "Eskişehir", "Gaziantep", "Hatay", "Isparta", "İstanbul", "İzmir", "Kahramanmaraş", "Kayseri",
             "Kocaeli", "Konya", "Kütahya", "Malatya", "Manisa", "Mardin", "Mersin", "Muğla", "Ordu", "Rize",
             "Sakarya", "Samsun", "Sivas", "Tekirdağ", "Tokat", "Trabzon", "Uşak", "Van", "Zonguldak", "Çanakkale",
             "Çorum", "Şanlıurfa", "Bolu", "Giresun", "Afyon", "Amasya", "Bartın", "Düzce", "Kırıkkale", "Niğde", "Yalova"]
TR_SUFFIX = ["spor", "Gençlik", "İdman Yurdu", "Belediye", "Demirspor", "Atletik", "Yıldız", "Gücü"]
EN_CITIES = ["Ashford", "Bristol", "Carlisle", "Derby", "Exeter", "Falmouth", "Grimsby", "Harlow", "Ipswich", "Kendal",
             "Lincoln", "Maidstone", "Northwich", "Oxford", "Preston", "Reading", "Stafford", "Taunton", "Wigan", "York",
             "Bath", "Blackpool", "Bolton", "Burnley", "Chester", "Coventry", "Crewe", "Doncaster", "Gloucester", "Halifax",
             "Hereford", "Hull", "Leeds", "Luton", "Mansfield", "Norwich", "Oldham", "Plymouth", "Salford", "Swindon",
             "Truro", "Walsall", "Watford", "Worcester", "Yeovil"]
EN_SUFFIX = ["Town", "United", "Rovers", "Athletic", "City", "Wanderers"]


def club_name(region_code: str, n: int) -> str | None:
    """n. kulup icin ad; havuz tukenirse None (cagiran eski adlandirmaya doner)."""
    if region_code == "TR":
        cities, sfx = TR_CITIES, TR_SUFFIX
    elif region_code == "EN":
        cities, sfx = EN_CITIES, EN_SUFFIX
    else:
        return None
    pool = [(c, s) for s in sfx for c in cities]
    if n >= len(pool):
        return None
    random.Random(7).shuffle(pool)
    c, s = pool[n]
    if region_code == "TR":
        return f"{c}{s}" if s == "spor" else f"{c} {s}"
    return f"{c} {s}"
