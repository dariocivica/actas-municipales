"""Provincias y cantones de Costa Rica (84 cantones)."""
import unicodedata

PROVINCIAS = {
    "San José": ["San José", "Escazú", "Desamparados", "Puriscal", "Tarrazú", "Aserrí", "Mora",
                 "Goicoechea", "Santa Ana", "Alajuelita", "Vázquez de Coronado", "Acosta", "Tibás",
                 "Moravia", "Montes de Oca", "Turrubares", "Dota", "Curridabat", "Pérez Zeledón",
                 "León Cortés Castro"],
    "Alajuela": ["Alajuela", "San Ramón", "Grecia", "San Mateo", "Atenas", "Naranjo", "Palmares",
                 "Poás", "Orotina", "San Carlos", "Zarcero", "Sarchí", "Upala", "Los Chiles",
                 "Guatuso", "Río Cuarto"],
    "Cartago": ["Cartago", "Paraíso", "La Unión", "Jiménez", "Turrialba", "Alvarado", "Oreamuno",
                "El Guarco"],
    "Heredia": ["Heredia", "Barva", "Santo Domingo", "Santa Bárbara", "San Rafael", "San Isidro",
                "Belén", "Flores", "San Pablo", "Sarapiquí"],
    "Guanacaste": ["Liberia", "Nicoya", "Santa Cruz", "Bagaces", "Carrillo", "Cañas", "Abangares",
                   "Tilarán", "Nandayure", "La Cruz", "Hojancha"],
    "Puntarenas": ["Puntarenas", "Esparza", "Buenos Aires", "Montes de Oro", "Osa", "Quepos",
                   "Golfito", "Coto Brus", "Parrita", "Corredores", "Garabito", "Monteverde",
                   "Puerto Jiménez"],
    "Limón": ["Limón", "Pococí", "Siquirres", "Talamanca", "Matina", "Guácimo"],
}

CANTON_PROVINCIA = {c: p for p, cs in PROVINCIAS.items() for c in cs}


def norm(s) -> str:
    """Minúsculas, sin tildes y sin espacios repetidos."""
    s = unicodedata.normalize("NFD", str(s or ""))
    s = "".join(ch for ch in s if unicodedata.category(ch) != "Mn")
    return " ".join(s.lower().split())


CANTONES = sorted(CANTON_PROVINCIA, key=norm)
_POR_LARGO = sorted(CANTON_PROVINCIA, key=len, reverse=True)


def normalizar_canton(texto: str) -> str:
    """Convierte 'Municipalidad de Perez Zeledon' en 'Pérez Zeledón'."""
    n = norm(texto)
    for pref in ("concejo municipal de ", "municipalidad de ", "municipalidad del ", "canton de ", "canton "):
        if n.startswith(pref):
            n = n[len(pref):]
    if not n:
        return ""
    for c in _POR_LARGO:
        if norm(c) == n:
            return c
    for c in _POR_LARGO:
        if norm(c) in n:
            return c
    return str(texto).strip()


def provincia_de(canton: str) -> str:
    return CANTON_PROVINCIA.get(canton, "Sin provincia")
