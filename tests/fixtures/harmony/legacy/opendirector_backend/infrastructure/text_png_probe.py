"""Verified UTF-8 and static PNG facts without an external media executable."""
import warnings
from fractions import Fraction
from PIL import Image,ImageOps,UnidentifiedImageError
from opendirector_contracts import ContractError
from .media_probe import FFprobeMediaProbe


class TextPngMediaProbe:
    def __init__(self):
        self.text=FFprobeMediaProbe()

    def describe(self,path,kind,size,*,browser_only=False,check=None):
        if check:check()
        if kind=='text':return self.text.describe(path,kind,size,browser_only=browser_only,check=check)
        if kind!='image':raise ContractError('CAPABILITY_UNAVAILABLE','Only UTF-8 text and static PNG are installed')
        try:
            with warnings.catch_warnings():
                warnings.simplefilter('error',Image.DecompressionBombWarning)
                with Image.open(path) as image:
                    if image.format!='PNG' or getattr(image,'n_frames',1)!=1 or getattr(image,'is_animated',False):
                        raise ContractError('INVALID_MEDIA','Expected a static PNG image')
                    image.verify()
                with Image.open(path) as image:
                    image.load()
                    width,height=image.size
                    displayed=ImageOps.exif_transpose(image)
                    display_width,display_height=displayed.size
                    if displayed is not image:displayed.close()
            if check:check()
            ratio=Fraction(display_width,display_height)
            return {'mimeType':'image/png','sizeBytes':size,'width':width,'height':height,
                    'displayAspectRatio':{'numerator':ratio.numerator,'denominator':ratio.denominator},
                    'displaySize':{'width':float(display_width),'height':float(display_height)}}
        except ContractError:raise
        except (OSError,ValueError,SyntaxError,UnidentifiedImageError,Image.DecompressionBombError,Image.DecompressionBombWarning) as error:
            raise ContractError('INVALID_MEDIA','PNG content could not be fully decoded and verified') from error
