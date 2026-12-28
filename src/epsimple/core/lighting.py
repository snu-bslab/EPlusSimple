
# ------------------------------------------------------------------------ #
#                                  MODULES                                 #
# ------------------------------------------------------------------------ #

# built-in modules
from __future__ import annotations
import math
from types import SimpleNamespace

# local modules
from idragon.utils import (
    validate_type ,
    validate_range,
)
from ..constants import AUTOID_PREFIX


# ---------------------------------------------------------------------------- #
#                                LIGHTING SYSTEM                               #
# ---------------------------------------------------------------------------- #

class LightingSystem:

    TYPE_MAPPER = {}

    def __init__(self,
        name:str,
        *,
        ID:str|None=None,
        ) -> None:

        self.name = name
        if ID is None:
            ID = f"{AUTOID_PREFIX.LIGHTING_SYSTEM}AUTOID{hex(id(self))}"
        self.__ID = ID

    @property
    def ID(self) -> str:
        return self.__ID


def _check_number(value:int|float) -> None:
    if isinstance(value, bool) or not math.isfinite(value):
        raise ValueError(f"Expected a finite lighting specification, got {value}.")


class LightingDensity(LightingSystem):

    def __init__(self,
        name   :str,
        density:int|float, # W/m2
        *,
        ID:str|None=None,
        ) -> None:

        super().__init__(name, ID=ID)
        self.density = density

    @property
    def density(self) -> int|float:
        return self.__density

    @density.setter
    @validate_type(int, float)
    @validate_range(min=0)
    def density(self, value:int|float) -> None:
        _check_number(value)
        self.__density = value

    @classmethod
    def from_json(cls, input:SimpleNamespace) -> LightingDensity:
        return cls(input.name, input.density, ID=input.id)


class Luminaire(LightingSystem):

    def __init__(self,
        name :str,
        power:int|float, # W per luminaire, including the driver
        *,
        ID:str|None=None,
        ) -> None:

        super().__init__(name, ID=ID)
        self.power = power

    @property
    def power(self) -> int|float:
        return self.__power

    @power.setter
    @validate_type(int, float)
    @validate_range(min=0)
    def power(self, value:int|float) -> None:
        _check_number(value)
        self.__power = value

    @classmethod
    def from_json(cls, input:SimpleNamespace) -> Luminaire:
        return cls(input.name, input.power, ID=input.id)


class DaylightingSystem(LightingSystem):

    def __init__(self,
        name      :str,
        area      :int|float, # m2 of collector aperture per unit
        efficiency:int|float, # output / incident luminous flux, including transport and diffuser
        *,
        ID:str|None=None,
        ) -> None:

        super().__init__(name, ID=ID)
        self.area       = area
        self.efficiency = efficiency

    @property
    def area(self) -> int|float:
        return self.__area

    @area.setter
    @validate_type(int, float)
    @validate_range(min=math.nextafter(0, math.inf))
    def area(self, value:int|float) -> None:
        _check_number(value)
        self.__area = value

    @property
    def efficiency(self) -> int|float:
        return self.__efficiency

    @efficiency.setter
    @validate_type(int, float)
    @validate_range(min=0, max=1)
    def efficiency(self, value:int|float) -> None:
        _check_number(value)
        self.__efficiency = value

    @classmethod
    def from_json(cls, input:SimpleNamespace) -> DaylightingSystem:
        return cls(input.name, input.area, input.efficiency, ID=input.id)


class Prism(DaylightingSystem):
    pass


class LightDuct(DaylightingSystem):
    pass


LightingSystem.TYPE_MAPPER = {
    "lighting_density": LightingDensity,
    "luminaire"       : Luminaire      ,
    "prism"           : Prism          ,
    "light_duct"      : LightDuct      ,
}
