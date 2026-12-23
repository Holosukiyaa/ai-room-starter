"""C1 计价规则 · 对外大门。

这里只放相对导入和 __all__：读完这个文件，就读完了本房全部对外接口。
"""

from ._calc import Discount, total
from ._errors import PricingError

__all__ = ["Discount", "PricingError", "total"]
