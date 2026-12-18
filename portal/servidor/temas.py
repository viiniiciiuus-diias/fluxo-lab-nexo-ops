"""Temas de cor por pessoa (17/12, redesign aprovado pelo usuário).

Cada pessoa escolhe a cor de DESTAQUE (um dos temas prontos ou uma cor qualquer). Todo o resto sai de uma conta só:
no modo escuro, o fundo, as superfícies e as linhas usam o matiz da cor escolhida, quase pretos; no claro, só a cor de
destaque muda. A cor de destaque é clareada (escuro) ou escurecida (claro) até ter contraste de pelo menos 4,5:1 com o
fundo (WCAG AA para texto), e o texto em cima dela (botão) é branco ou quase preto, o que der mais contraste.

As cores de SITUAÇÃO não mudam com o tema: verde = ok, âmbar = atenção, vermelho-alaranjado = erro, cinza = neutro.

Saída: CSS com as variáveis que o portal.css já usa (--asfalto, --chapa, --vermelho...) + as novas (--destaque...).
Assim as telas antigas (usuários, perfis, registro) mudam de cor sem mexer nelas.
"""
import colorsys
import re

PADRAO = "nexo"     # portfólio: o padrão é o ciano Nexo Ops; o vermelho do sistema real fica como opção
# id: (nome na tela, cor principal, cor secundária). 17/12 (usuário: "deveria ser vermelho mas está rosa, mais puxado para
# um vermelho escuro"): vermelho escuro #C1121F com vinho #8E0E1A (era #F03A4F com laranja). Para TEXTO em vermelho o
# servidor usa uma versão mais clara do mesmo vermelho (#EA1C2B), porque o escuro não chega a 4,5:1 no fundo preto.
PRESETS = {
    "nexo": ("Nexo Ops (padrão)", "#168FA0", "#0B7383"),
    "vermelho": ("Vermelho", "#C1121F", "#8E0E1A"),
    "azul": ("Azul", "#22D3EE", "#8B5CF6"),
    "verde": ("Verde", "#34D399", "#22D3EE"),
    "violeta": ("Violeta", "#A78BFA", "#F472B6"),
    "ambar": ("Âmbar", "#FBBF24", "#F97316"),
}
_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")


def normalizar(valor):
    """id de tema pronto ou '#RRGGBB' (maiúsculo). Qualquer outra coisa: None."""
    valor = str(valor or "").strip()
    if valor in PRESETS:
        return valor
    if _HEX.match(valor):
        return valor.upper()
    return None


# --------------------------------------------------------------------------- cor
def _rgb(h):
    return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))


def _hex(rgb):
    return "#" + "".join(f"{max(0, min(255, round(v))):02X}" for v in rgb)


def _hsl(h):
    r, g, b = (v / 255 for v in _rgb(h))
    hh, ll, ss = colorsys.rgb_to_hls(r, g, b)
    return hh * 360, ss * 100, ll * 100


def _de_hsl(h, s, l):
    r, g, b = colorsys.hls_to_rgb((h % 360) / 360, max(0, min(100, l)) / 100, max(0, min(100, s)) / 100)
    return _hex((r * 255, g * 255, b * 255))


def _lum(h):
    def canal(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (canal(v) for v in _rgb(h))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contraste(a, b):
    la, lb = _lum(a), _lum(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


def _rgba(h, a):
    r, g, b = _rgb(h)
    return f"rgba({r}, {g}, {b}, {a})"


def _ate_contraste(cor, fundo, minimo, passo):
    """Muda a luminosidade da cor (passo + clareia, - escurece) até o contraste com o fundo chegar ao mínimo."""
    h, s, l = _hsl(cor)
    atual = cor
    while contraste(atual, fundo) < minimo and (l < 100 if passo > 0 else l > 0):
        l += passo
        atual = _de_hsl(h, s, l)
    return atual


def _sobre(cor):
    """Texto em cima da cor (botão): branco ou quase preto, o que tiver mais contraste."""
    return "#FFFFFF" if contraste("#FFFFFF", cor) >= contraste("#140A0D", cor) else "#140A0D"


# --------------------------------------------------------------------------- tokens
def cores(destaque=PADRAO):
    """(principal, secundária) do tema."""
    destaque = normalizar(destaque) or PADRAO
    if destaque in PRESETS:
        return PRESETS[destaque][1], PRESETS[destaque][2]
    h, s, _l = _hsl(destaque)
    return destaque, _de_hsl(h + 28, max(60, s), 58)


def tokens(destaque=PADRAO, modo="escuro"):
    """Variáveis CSS do tema. Modo claro: só as de destaque (os neutros claros ficam os do portal.css)."""
    cor, cor2 = cores(destaque)
    h, s, _l = _hsl(cor)
    if modo == "claro":
        fundo = "#FFFFFF"
        principal = _ate_contraste(cor, fundo, 4.5, -2)
        h2, s2, l2 = _hsl(principal)
        return {
            "--vermelho": principal, "--vinho": _de_hsl(h2, s2, l2 - 8), "--vermelho-claro": principal,
            "--destaque": principal, "--destaque-texto": principal, "--destaque-2": _ate_contraste(cor2, fundo, 3, -2), "--sobre-destaque": _sobre(principal),
            "--destaque-suave": _rgba(principal, .10), "--brilho": _rgba(principal, .22),
        }
    sat = min(s, 70)
    bg = _de_hsl(h, sat * .55, 3.2)
    # cor cheia (botão, traço, barra): 3:1 basta (WCAG para elementos gráficos); texto em destaque: 4,5:1
    principal = _ate_contraste(cor, bg, 3, 2)
    texto = _ate_contraste(cor, bg, 4.5, 2)
    h2, s2, l2 = _hsl(principal)
    return {
        "--asfalto": bg, "--fundo-2": _de_hsl(h, sat * .6, 5.6), "--lateral": _de_hsl(h, sat * .55, 4.4),
        "--chapa": _de_hsl(h, sat * .45, 8), "--chapa-2": _de_hsl(h, sat * .45, 11.5),
        "--linha": _rgba(_de_hsl(h, 100, 82), .13), "--linha-forte": _rgba(_de_hsl(h, 100, 82), .24),
        "--texto": _de_hsl(h, 60, 97.5), "--fraco": _de_hsl(h, 14, 64), "--apagado": _de_hsl(h, 10, 47),
        "--vermelho": principal, "--vinho": _de_hsl(h2, s2, max(l2 - 12, 20)), "--vermelho-claro": texto,
        "--destaque": principal, "--destaque-texto": texto, "--destaque-2": cor2, "--sobre-destaque": _sobre(principal),
        "--destaque-suave": _rgba(principal, .14), "--brilho": _rgba(principal, .36),
        "--cc-camada": f"linear-gradient(180deg, {_rgba(_de_hsl(h, sat * .5, 10), .78)} 0%, {_rgba(_de_hsl(h, sat * .5, 7), .72)} 100%)",
        "--cc-borda": _rgba(_de_hsl(h, 100, 82), .13),
    }


def css(destaque=PADRAO, modo="escuro"):
    """Folha de estilo do tema da pessoa (servida em /tema.css, depois do portal.css)."""
    modo = "claro" if modo == "claro" else "escuro"
    corpo = ";\n  ".join(f"{k}: {v}" for k, v in tokens(destaque, modo).items())
    return f'html[data-tema="{modo}"] {{\n  {corpo};\n}}\n'


def resumo(destaque=PADRAO):
    """Contrastes medidos no modo escuro, para mostrar na tela de aparência."""
    t = tokens(destaque, "escuro")
    return {"destaque": round(contraste(t["--destaque-texto"], t["--asfalto"]), 1),
            "cheia": round(contraste(t["--destaque"], t["--asfalto"]), 1),
            "texto_fraco": round(contraste(t["--fraco"], t["--asfalto"]), 1),
            "botao": round(contraste(t["--sobre-destaque"], t["--destaque"]), 1)}
