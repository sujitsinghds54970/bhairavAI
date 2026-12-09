from pathlib import Path
from typing import Any

from PIL import Image
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.xmlchemy import OxmlElement
from pptx.util import Emu, Inches, Pt

SLIDE_WIDTH = Inches(13.333)
SLIDE_HEIGHT = Inches(7.5)
BACKGROUND_COLOR = RGBColor(20, 24, 39)
TITLE_COLOR = RGBColor(255, 255, 255)
BODY_COLOR = RGBColor(226, 232, 240)
ACCENT_COLOR = RGBColor(139, 92, 246)


def create_rich_pptx(
    slides_data: list[dict[str, Any]],
    output_path: str | Path,
) -> str:
    if not slides_data:
        raise ValueError("A presentation must contain at least one slide.")
    if len(slides_data) > 30:
        raise ValueError("A presentation cannot contain more than 30 slides.")

    presentation = Presentation()
    presentation.slide_width = SLIDE_WIDTH
    presentation.slide_height = SLIDE_HEIGHT
    blank_layout = presentation.slide_layouts[6]

    for slide_data in slides_data:
        slide = presentation.slides.add_slide(blank_layout)
        background = slide.background.fill
        background.solid()
        background.fore_color.rgb = BACKGROUND_COLOR

        accent = slide.shapes.add_shape(
            MSO_SHAPE.RECTANGLE,
            Inches(0.55),
            Inches(0.6),
            Inches(0.12),
            Inches(0.65),
        )
        accent.fill.solid()
        accent.fill.fore_color.rgb = ACCENT_COLOR
        accent.line.fill.background()

        title_box = slide.shapes.add_textbox(
            Inches(0.9),
            Inches(0.55),
            Inches(11.8),
            Inches(0.8),
        )
        title_frame = title_box.text_frame
        title_frame.clear()
        title_frame.vertical_anchor = MSO_ANCHOR.MIDDLE
        title_paragraph = title_frame.paragraphs[0]
        title_paragraph.text = str(slide_data.get("title", ""))
        title_paragraph.alignment = PP_ALIGN.LEFT
        title_run = title_paragraph.runs[0]
        title_run.font.name = "Aptos Display"
        title_run.font.size = Pt(30)
        title_run.font.bold = True
        title_run.font.color.rgb = TITLE_COLOR

        image_path = slide_data.get("image_path")
        if image_path:
            path = Path(str(image_path))
            if not path.is_file():
                raise FileNotFoundError(f"Presentation image not found: {path.name}")
            with Image.open(path) as image:
                image_width, image_height = image.size
            if image_width <= 0 or image_height <= 0:
                raise ValueError(f"Presentation image is empty: {path.name}")
            max_width = Inches(6.1)
            max_height = Inches(4.85)
            scale = min(max_width / image_width, max_height / image_height)
            picture_width = int(image_width * scale)
            picture_height = int(image_height * scale)
            picture_left = Emu(Inches(0.9) + (max_width - picture_width) // 2)
            picture_top = Emu(Inches(1.65) + (max_height - picture_height) // 2)
            slide.shapes.add_picture(
                str(path),
                picture_left,
                picture_top,
                width=Emu(picture_width),
                height=Emu(picture_height),
            )
            text_left = Inches(7.35)
            text_width = Inches(5.1)
        else:
            text_left = Inches(1.0)
            text_width = Inches(11.3)

        bullets = slide_data.get("bullets", [])
        if not isinstance(bullets, list):
            raise ValueError("Slide bullets must be a list of strings.")
        bullet_box = slide.shapes.add_textbox(
            text_left,
            Inches(1.75),
            text_width,
            Inches(4.8),
        )
        bullet_frame = bullet_box.text_frame
        bullet_frame.clear()
        bullet_frame.word_wrap = True
        for index, bullet in enumerate(bullets):
            paragraph = (
                bullet_frame.paragraphs[0]
                if index == 0
                else bullet_frame.add_paragraph()
            )
            paragraph.text = str(bullet)
            paragraph.level = 0
            paragraph.space_after = Pt(14)
            paragraph.line_spacing = 1.15
            paragraph.font.name = "Aptos"
            paragraph.font.size = Pt(19)
            paragraph.font.color.rgb = BODY_COLOR
            bullet_properties = paragraph._p.get_or_add_pPr()
            bullet_properties.set("marL", str(Inches(0.28)))
            bullet_properties.set("indent", str(Inches(-0.2)))
            bullet_character = OxmlElement("a:buChar")
            bullet_character.set("char", "•")
            bullet_properties.append(bullet_character)

    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    presentation.save(str(output))
    return str(output)
