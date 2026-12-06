"""
Outro effects manager ("✨ Эффект в конце").

1. Automatically loads any custom video files dropped into `assets/outros/`
   (e.g. `Взрыв.mp4`, `Окак.mp4`, `Титры.mp4`) and probes their exact duration.
2. Provides 10 built-in procedural outro clips generated via FFmpeg on first use
   and cached on disk, so every menu button works immediately out of the box.
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from pathlib import Path

from .probe import probe_media

log = logging.getLogger(__name__)

VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".webm"}
FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
]


def _pick_font() -> str:
    for p in FONT_CANDIDATES:
        if Path(p).exists():
            return p
    return ""


@dataclass(frozen=True)
class OutroSpec:
    slug: str
    title: str
    duration: float
    custom_path: Path | None = None  # If None -> built-in procedural clip


BUILTIN_OUTROS: list[OutroSpec] = [
    OutroSpec("explosion", "Взрыв", 1.2),
    OutroSpec("plot_twist", "Вот это поворот!", 1.8),
    OutroSpec("to_be_continued", "To Be Continued", 2.5),
    OutroSpec("okak", "Окак", 1.8),
    OutroSpec("suspicious", "Подозрительно", 2.2),
    OutroSpec("screamer", "Скример", 1.6),
    OutroSpec("credits", "Титры", 4.0),
    OutroSpec("nuke", "Ядерный взрыв", 3.0),
    OutroSpec("glitch", "Помехи VHS", 1.5),
    OutroSpec("the_end", "Конец", 1.8),
]


def _escape_drawtext(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace(":", "\\:")
        .replace("'", "\\'")
        .replace("%", "\\%")
    )


def _drawtext_expr(
    text: str,
    *,
    fontsize: int = 56,
    fontcolor: str = "white",
    y_expr: str = "(h-text_h)/2",
    extra: str = "",
) -> str:
    font = _pick_font()
    font_part = f"fontfile={font}:" if font else ""
    esc = _escape_drawtext(text)
    suffix = f":{extra}" if extra else ""
    return (
        f"drawtext={font_part}text='{esc}':fontsize={fontsize}:fontcolor={fontcolor}:"
        f"x=(w-text_w)/2:y={y_expr}:shadowcolor=black@0.8:shadowx=3:shadowy=3{suffix}"
    )


async def _generate_builtin_outro(slug: str, dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".tmp.mp4")

    # Standardize all built-in clips to 720x720 30fps stereo 44.1kHz H.264/AAC
    w, h, fps = 720, 720, 30
    dur = next((o.duration for o in BUILTIN_OUTROS if o.slug == slug), 2.0)

    if slug == "explosion":
        vf = (
            f"color=c=#ff5500:s={w}x{h}:r={fps}:d={dur},"
            f"geq=r='clip(255-180*hypot(X-W/2,Y-H/2)/(W/2)+80*sin(T*28),0,255)':"
            f"g='clip(210-220*hypot(X-W/2,Y-H/2)/(W/2)+50*cos(T*35),0,255)':"
            f"b='clip(90-180*hypot(X-W/2,Y-H/2)/(W/2),0,255)',"
            f"fade=t=out:st={dur - 0.35:.2f}:d=0.35,"
            f"{_drawtext_expr('BOOM!', fontsize=110, fontcolor='#fff8d0')}"
        )
        af = (
            f"anoisesrc=d={dur}:c=pink:r=44100:a=0.85,"
            f"lowpass=f=240,bass=g=14:f=70,afade=t=out:st=0.15:d={dur - 0.15:.2f}"
        )
    elif slug == "nuke":
        vf = (
            f"color=c=#ffffff:s={w}x{h}:r={fps}:d={dur},"
            f"geq=r='clip(255-60*T,0,255)':"
            f"g='clip(255-140*T-90*hypot(X-W/2,Y-H/2)/(W/2),0,255)':"
            f"b='clip(240-260*T,0,255)',"
            f"noise=alls=12:allf=t,"
            f"fade=t=out:st={dur - 0.6:.2f}:d=0.6,"
            f"{_drawtext_expr('NUCLEAR', fontsize=86, fontcolor='#fff2cc', y_expr='h*0.42')},"
            f"{_drawtext_expr('DETECTED', fontsize=56, fontcolor='#ff3300', y_expr='h*0.56')}"
        )
        af = (
            f"anoisesrc=d={dur}:c=brown:r=44100:a=0.95,"
            f"lowpass=f=180,bass=g=16:f=55,afade=t=in:st=0:d=0.1,afade=t=out:st={dur - 0.8:.2f}:d=0.8"
        )
    elif slug == "plot_twist":
        vf = (
            f"color=c=#11131a:s={w}x{h}:r={fps}:d={dur},"
            f"{_drawtext_expr('ВОТ ЭТО', fontsize=74, fontcolor='#ffd54f', y_expr='h*0.36')},"
            f"{_drawtext_expr('ПОВОРОТ!', fontsize=82, fontcolor='white', y_expr='h*0.52')},"
            f"fade=t=in:st=0:d=0.15,fade=t=out:st={dur - 0.3:.2f}:d=0.3"
        )
        af = (
            f"aevalsrc='0.35*sin(2*PI*146.8*t)*(lt(t,0.45))+0.4*sin(2*PI*138.6*t)*(gte(t,0.5)*lt(t,0.95))+"
            f"0.45*(sin(2*PI*110*t)+0.5*sin(2*PI*164.8*t))*(gte(t,1.0))':d={dur}:s=44100,"
            f"afade=t=out:st={dur - 0.35:.2f}:d=0.35"
        )
    elif slug == "to_be_continued":
        vf = (
            f"color=c=#c8a96e:s={w}x{h}:r={fps}:d={dur},"
            f"drawbox=x=60:y=295:w=600:h=130:color=#1b150e@0.92:t=fill,"
            f"drawbox=x=60:y=295:w=600:h=130:color=#f3e1b6:t=5,"
            f"{_drawtext_expr('To Be Continued  ==>', fontsize=44, fontcolor='#f7ead0')},"
            f"fade=t=in:st=0:d=0.2,fade=t=out:st={dur - 0.3:.2f}:d=0.3"
        )
        af = (
            f"aevalsrc='0.35*(sin(2*PI*196*t)+0.4*sin(2*PI*293.7*t))*exp(-1.2*mod(t,0.6))':d={dur}:s=44100,"
            f"aecho=0.8:0.8:60:0.3,afade=t=out:st={dur - 0.4:.2f}:d=0.4"
        )
    elif slug == "okak":
        vf = (
            f"color=c=#0a0a0c:s={w}x{h}:r={fps}:d={dur},"
            f"{_drawtext_expr('ОКАК.', fontsize=120, fontcolor='white')},"
            f"fade=t=in:st=0:d=0.1,fade=t=out:st={dur - 0.3:.2f}:d=0.3"
        )
        af = (
            f"aevalsrc='0.55*sin(2*PI*(110-55*min(t,1))*t)*exp(-1.5*t)':d={dur}:s=44100,"
            f"bass=g=10:f=75,afade=t=out:st={dur - 0.3:.2f}:d=0.3"
        )
    elif slug == "suspicious":
        vf = (
            f"color=c=#141418:s={w}x{h}:r={fps}:d={dur},"
            f"drawbox=x=0:y=0:w=720:h=120:color=black:t=fill,"
            f"drawbox=x=0:y=600:w=720:h=120:color=black:t=fill,"
            f"{_drawtext_expr('ПОДОЗРИТЕЛЬНО...', fontsize=56, fontcolor='#e0e0e0')},"
            f"fade=t=in:st=0:d=0.25,fade=t=out:st={dur - 0.35:.2f}:d=0.35"
        )
        af = (
            f"aevalsrc='0.3*(sin(2*PI*82.4*t)+sin(2*PI*87.3*t))':d={dur}:s=44100,"
            f"afade=t=in:st=0:d=0.2,afade=t=out:st={dur - 0.4:.2f}:d=0.4"
        )
    elif slug == "screamer":
        vf = (
            f"color=c=#000000:s={w}x{h}:r={fps}:d={dur},"
            f"geq=r='if(lt(mod(N,2),1),255,20)':g='if(lt(mod(N,3),1),220,0)':b='if(lt(mod(N,4),1),200,0)',"
            f"noise=alls=40:allf=t+u,"
            f"{_drawtext_expr('!!!', fontsize=180, fontcolor='white')}"
        )
        af = (
            f"aevalsrc='0.45*sin(2*PI*880*t)+0.4*sin(2*PI*932*t)+0.35*sin(2*PI*1397*t)':d={dur}:s=44100,"
            f"alimiter=limit=0.9,afade=t=out:st={dur - 0.25:.2f}:d=0.25"
        )
    elif slug == "credits":
        vf = (
            f"color=c=#000000:s={w}x{h}:r={fps}:d={dur},"
            f"{_drawtext_expr('Directed by', fontsize=44, fontcolor='#cccccc', y_expr='h*0.36')},"
            f"{_drawtext_expr('ROBERT B. WEIDE', fontsize=64, fontcolor='white', y_expr='h*0.48')},"
            f"{_drawtext_expr('Executive Producer: Telegram', fontsize=30, fontcolor='#888888', y_expr='h*0.64')},"
            f"fade=t=in:st=0:d=0.35,fade=t=out:st={dur - 0.5:.2f}:d=0.5"
        )
        af = (
            f"aevalsrc='0.32*(sin(2*PI*116.5*t)*(lt(mod(t,1),0.45))+sin(2*PI*146.8*t)*(gte(mod(t,1),0.5)*lt(mod(t,1),0.9)))':d={dur}:s=44100,"
            f"lowpass=f=700,afade=t=in:st=0:d=0.1,afade=t=out:st={dur - 0.5:.2f}:d=0.5"
        )
    elif slug == "glitch":
        vf = (
            f"color=c=#101018:s={w}x{h}:r={fps}:d={dur},"
            f"noise=alls=65:allf=t+u,"
            f"eq=contrast=1.5:saturation=1.4,"
            f"{_drawtext_expr('NO SIGNAL', fontsize=72, fontcolor='#00ffaa')}"
        )
        af = (
            f"anoisesrc=d={dur}:c=white:r=44100:a=0.35,"
            f"bandpass=f=1800:w=2200,afade=t=out:st={dur - 0.25:.2f}:d=0.25"
        )
    else:  # the_end
        vf = (
            f"color=c=#000000:s={w}x{h}:r={fps}:d={dur},"
            f"{_drawtext_expr('КОНЕЦ', fontsize=86, fontcolor='white')},"
            f"fade=t=in:st=0:d=0.4,fade=t=out:st={dur - 0.45:.2f}:d=0.45"
        )
        af = (
            f"aevalsrc='0.25*(sin(2*PI*261.6*t)+sin(2*PI*329.6*t)+sin(2*PI*392.0*t))*exp(-1.4*t)':d={dur}:s=44100,"
            f"afade=t=out:st={dur - 0.4:.2f}:d=0.4"
        )

    proc = await asyncio.create_subprocess_exec(
        "ffmpeg",
        "-y",
        "-f", "lavfi", "-i", vf,
        "-f", "lavfi", "-i", af,
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "128k", "-ac", "2", "-ar", "44100",
        "-shortest", "-movflags", "+faststart",
        str(tmp),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    _, stderr = await proc.communicate()
    if proc.returncode != 0:
        raise RuntimeError(f"Failed generating builtin outro {slug}: {stderr.decode(errors='replace')[-400:]}")
    tmp.replace(dest)
    return dest


class OutroManager:
    def __init__(self, custom_dir: Path, builtin_dir: Path) -> None:
        self.custom_dir = custom_dir
        self.builtin_dir = builtin_dir
        self._catalog: list[OutroSpec] = []
        self._by_slug: dict[str, OutroSpec] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    async def refresh(self) -> list[OutroSpec]:
        items: list[OutroSpec] = []
        seen_titles: set[str] = set()

        # 1. Load custom clips dropped into assets/outros/
        if self.custom_dir.exists():
            for p in sorted(self.custom_dir.iterdir()):
                if p.is_file() and p.suffix.lower() in VIDEO_EXTS:
                    try:
                        pr = await probe_media(p)
                        slug = f"c_{abs(hash(p.name)) % 100000:05d}"
                        title = p.stem.replace("_", " ").strip()
                        items.append(OutroSpec(slug=slug, title=title, duration=round(pr.duration, 1), custom_path=p))
                        seen_titles.add(title.lower())
                    except Exception as exc:
                        log.warning("Skipping invalid custom outro %s: %s", p.name, exc)

        # 2. Append built-in procedural outros not shadowed by custom ones
        for spec in BUILTIN_OUTROS:
            if spec.title.lower() not in seen_titles:
                items.append(spec)

        self._catalog = items
        self._by_slug = {o.slug: o for o in items}
        return items

    @property
    def catalog(self) -> list[OutroSpec]:
        return self._catalog

    def get(self, slug: str | None) -> OutroSpec | None:
        if not slug or slug == "none":
            return None
        return self._by_slug.get(slug)

    def label(self, slug: str | None) -> str:
        spec = self.get(slug)
        return spec.title if spec else "нет"

    async def resolve_path(self, slug: str) -> Path:
        spec = self.get(slug)
        if not spec:
            raise ValueError(f"Unknown outro: {slug}")
        if spec.custom_path and spec.custom_path.exists():
            return spec.custom_path

        dest = self.builtin_dir / f"{spec.slug}.mp4"
        if dest.exists() and dest.stat().st_size > 1024:
            return dest

        lock = self._locks.setdefault(spec.slug, asyncio.Lock())
        async with lock:
            if dest.exists() and dest.stat().st_size > 1024:
                return dest
            return await _generate_builtin_outro(spec.slug, dest)
