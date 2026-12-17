from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile


def docx_bytes(body, *, prefix='', encoding='utf-8', nested=False, cp437_extra_without_utf8_flag=False):
    override = ('<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-'
                'officedocument.wordprocessingml.document.main+xml"/>')
    if nested:
        override = f'<Group>{override}</Group>'
    document = (prefix + '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                f'<w:body>{body}</w:body></w:document>')
    buffer = BytesIO()
    with ZipFile(buffer, 'w', ZIP_DEFLATED) as package:
        package.writestr('[Content_Types].xml',
                         f'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">{override}</Types>')
        package.writestr('word/document.xml', document.encode(encoding))
        if cp437_extra_without_utf8_flag:
            package.writestr('legacy-X-note.txt', 'legacy attachment')
    data = buffer.getvalue()
    if cp437_extra_without_utf8_flag:
        return data.replace(b'legacy-X-note.txt', 'legacy-é-note.txt'.encode('cp437'))
    return data


if __name__ == '__main__':
    import json
    import sys

    sys.stdout.buffer.write(docx_bytes(**json.loads(sys.stdin.buffer.read())))
