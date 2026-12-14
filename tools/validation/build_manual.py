"""Build the illustrated manual from Markdown. See docs/BUILD.md.

Page markers preserve the approved page breaks. The typesetter fits modest
changes within each page and rejects pages that need editorial reflow.
"""
from html import escape
import importlib.util
from pathlib import Path
import re
import sys
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, Image, Table, TableStyle

DOC = Path(__file__).resolve().parents[2]/'docs'
FONTS = Path(importlib.util.find_spec('matplotlib').origin).parent/'mpl-data/fonts/ttf'
for name, suffix in [('Book',''), ('Bold','-Bold'), ('Italic','-Oblique'), ('Code','Mono')]:
    pdfmetrics.registerFont(TTFont(name, str(FONTS/f'DejaVuSans{suffix}.ttf')))
pdfmetrics.registerFontFamily('Book', normal='Book', bold='Bold', italic='Italic')
INK, NAVY, RUST, GREY = '#24313b','#19394e','#a15c3b','#526470'
W,H = A4
X = 48.19
WIDTH = W-2*X
# Widths in points for small dialogue captures. Landscape figures use full width.
SMALL = dict(jeanne=290, ctx=319, portable=379, sun=259, request=379, redcontrast=379, activity=362)
COLUMNS = {'Observation':[127,79,109,92], 'CaSSIS image':[160,138], 'Command':[117],
           'Status':[68], 'Instrument':[76,242], 'Quantity':[90], 'Representation':[107],
           'Centre':[145], 'Layers filter':[86], 'Intention':[115,117], 'Source':[100],
           'Shortcut':[138], 'Option':[112], 'Term':[106]}


def slug(s):
    return re.sub(r'[^\w -]','',s.lower()).replace(' ','-')


def inline(s):
    s = escape(s)
    s = re.sub(r'\*\*([^*]+)\*\*',r'<b>\1</b>',s)
    s = re.sub(r'`([^`]+)`',r'<font name="Code" size="8.5">\1</font>',s)
    s = re.sub(r'\[([^]]+)\]\((#[^)]+)\)',r'<a href="\2" color="#263b4a">\1</a>',s)
    return re.sub(r'\[([^]]+)\]\(([^)]+)\)',r'<a href="\2" color="#256484"><u>\1</u></a>',s)


def paragraph(text,size=10,lead=14.2,color=INK,font='Book',indent=0,first=0):
    return Paragraph(inline(text),ParagraphStyle('manual',fontName=font,fontSize=size,
        leading=lead,textColor=HexColor(color),leftIndent=indent,firstLineIndent=first))


def table(block):
    rows = [[s.strip() for s in line.strip('|').split('|')] for line in block.splitlines()]
    del rows[1]
    first=rows[0][0]
    widths=COLUMNS.get(first,[130] if len(rows[0])==2 else [160,175])
    if first=='Command' and rows[0][1]=='Purpose':
        widths=[112]
    if first in ('Catalogue entry','Acquisition'):
        widths=[245]
    assert all(len(row)==len(widths)+1 for row in rows),rows[0]
    values=[[paragraph(s,8.8,12,INK if i else NAVY,'Book' if i else 'Bold') for s in row]
            for i,row in enumerate(rows)]
    return Table(values,colWidths=widths+[WIDTH-sum(widths)],style=TableStyle([
        ('BACKGROUND',(0,0),(-1,0),HexColor('#e1e9ee')),
        ('ROWBACKGROUNDS',(0,1),(-1,-1),[HexColor('#ffffff'),HexColor('#f4f7f8')]),
        ('LINEBELOW',(0,0),(-1,-1),.35,HexColor('#cdd7df')),
        ('VALIGN',(0,0),(-1,-1),'TOP'),('TOPPADDING',(0,0),(-1,-1),4.2),
        ('BOTTOMPADDING',(0,0),(-1,-1),4.2),
        ('LEFTPADDING',(0,0),(-1,-1),5),('RIGHTPADDING',(0,0),(-1,-1),4)]))


def compose(blocks,num,pages):
    result=[]
    width=WIDTH
    def put(item,top=0,bottom=6,rule=False,title='',w=WIDTH):
        h=item.wrap(w,H)[1]
        result.append((item,w,h,top if result else 0,bottom,rule,title))
    for i,s in enumerate(blocks):
        if s.startswith('!['):
            path=DOC/s.split('](')[1][:-1]
            pic=Image(str(path))
            width=SMALL.get(path.stem.removeprefix('guide-'),WIDTH)
            pic.drawHeight=width*pic.imageHeight/pic.imageWidth
            pic.drawWidth=width
            put(pic,3,4,w=width)
        elif s.startswith('*') and not s.startswith('**') and s.endswith('*'):
            put(paragraph(s[1:-1],8.5,12,GREY),0,10,w=width)
            width=WIDTH
        elif s.startswith('|'):
            put(table(s),2,8)
        elif s.startswith('- ['):
            for row in s.splitlines():
                title,key=re.fullmatch(r'- \[(.*)\]\(#(.*)\)',row).groups()
                target=str(pages[key])
                dots=int((WIDTH-pdfmetrics.stringWidth(title+target,'Book',10)-6)/pdfmetrics.stringWidth('.','Book',10))
                put(paragraph(f'[{title} {"."*dots} {target}](#{key})',10,13.6),0,0)
        elif num==1:
            size,color,font,gap={0:(10,RUST,'Book',18),1:(47,NAVY,'Bold',3),
                2:(26,GREY,'Book',14),3:(15,INK,'Book',28),6:(14,RUST,'Book',8),
                7:(11,'#455c68','Book',0)}[i]
            put(paragraph(s.lstrip('# '),size,size*1.23,color,font),0,gap)
        elif s in ('PART I','PART II','APPENDICES'):
            put(paragraph(s,12,16,RUST),0,10,True)
        elif s.startswith('## '):
            title=s[3:]
            size=32 if title in ('Quick start','Reference','Reference material') else 23 if num==2 else 21
            put(paragraph(title,size,size*1.2,NAVY,'Bold'),10,11,size==21,title)
        elif s.startswith('### '):
            title=s[4:]
            if num==2:
                put(paragraph(title,11,14,RUST,'Bold'),9,3)
            else:
                put(paragraph(title,14,17,NAVY,'Bold'),7,6,False,title)
        elif s.startswith('↓'):
            put(paragraph(s,10,13,RUST,'Bold',165),0,4)
        elif i==2 and blocks[0] in ('PART I','PART II','APPENDICES'):
            put(paragraph(s,13,18,GREY),0,17)
        elif re.match(r'^\d+\.\s',s):
            put(paragraph(s,indent=22,first=-15))
        elif s.startswith('`'):
            put(paragraph(s,9,13,NAVY,indent=10),2,7)
        elif s.startswith('**Choose how'):
            put(paragraph(s,10,14,RUST),3,3)
        else:
            put(paragraph(s))
    return result


def render():
    src=(DOC/'USER_MANUAL.md').read_text(encoding='utf-8-sig')
    sections=[s.strip().split('\n\n') for s in re.split(r'<!-- page \d+ -->',src) if s.strip()]
    pages={slug(s.lstrip('# ')):n for n,blocks in enumerate(sections,1)
           for s in blocks if s.startswith('#')}
    target=Path(sys.argv[1]) if len(sys.argv)>1 else DOC/'MarsExplorer_User_Manual.pdf'
    pdf=Canvas(str(target),pagesize=A4,invariant=True)
    pdf.setTitle('MarsExplorer User Manual - v4.8d.2')
    pdf.setAuthor('MarsExplorer')
    pdf.setSubject('Embedded typeface licence\n'+(FONTS/'LICENSE_DEJAVU').read_text(encoding='utf8'))
    for n,blocks in enumerate(sections,1):
        items=compose(blocks,n,pages)
        start=98 if n==1 else 51
        total=sum(h+a+b+(11 if rule else 0) for _,_,h,a,b,rule,_ in items)
        scale=min(1,(H-start-47)/total)
        print(n,round(scale,3))
        if scale<.82:
            raise ValueError(f'Reflow page {n}')
        if n!=1:
            pdf.setFillColor(HexColor('#60707f'))
            pdf.setFont('Book',8)
            pdf.drawString(X,H-28,'MARSEXPLORER / USER MANUAL')
            pdf.drawString(X,23,'v4.8d.2')
            pdf.setFont('Book',10)
            pdf.drawRightString(W-X,22,str(n))
        pdf.saveState()
        pdf.translate(X,H-start)
        pdf.scale(1,scale)
        y=0
        for item,w,h,before,after,rule,title in items:
            y-=before
            if rule:
                pdf.setFillColor(HexColor('#ba6744'))
                pdf.rect(0,y-2,WIDTH,2,fill=1,stroke=0)
                y-=11
            if title:
                key=slug(title)
                pdf.bookmarkPage(key,fit='FitH',top=H-start+y*scale+14)
                if key in ('how-an-investigation-is-organised','contents') or any(
                    s=='## '+title for s in blocks):
                    pdf.addOutlineEntry(title,key)
            y-=h
            item.drawOn(pdf,(WIDTH-w)/2,y)
            y-=after
        pdf.restoreState()
        pdf.showPage()
    pdf.save()


if __name__=='__main__':
    render()
