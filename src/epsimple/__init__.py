
# ---------------------------------------------------------------------------- #
#                       ENVIRONMENT VALIDATION AND SETUP                       #
# ---------------------------------------------------------------------------- #

import sys
from .constants import PackageInfo

# check Python version
if sys.version_info < PackageInfo.REQUIRED_PYTHON:
    raise ImportError(
        f"{PackageInfo.NAME} requires Python version {','.join(map(str,PackageInfo.REQUIRED_PYTHON))} or higher\n",
        f"You are using Python {sys.version} at {sys.executable}"
    )

# ---------------------------------------------------------------------------- #
#                               INTERNAL IMPORTS                               #
# ---------------------------------------------------------------------------- #

# core classes and functions
from .core import *
from .api  import (
    run_grjson   ,
    run_grexcel  ,
    get_database ,
    convert_inputformat,
)


# ---------------------------------------------------------------------------- #
#                              CONVENIENCE ALIASES                             #
# ---------------------------------------------------------------------------- #

# package info
__name__    = PackageInfo.NAME
__version__ = ".".join(str(v) for v in PackageInfo.VERSION)

# factory function
read_grjson  = GreenRetrofitModel.from_grjson
read_grexcel = GreenRetrofitModel.from_excel


# ---------------------------------------------------------------------------- #
#                                CLEAR VARIABLES                               #
# ---------------------------------------------------------------------------- #

del (
    # module
    sys,
    # function
    check_modules,
    # class
    PackageInfo,
    # variable
    module_validity,
    missing_module ,
)