
# ------------------------------------------------------------------------ #
#                                  MODULES                                 #
# ------------------------------------------------------------------------ #

# built-in modules
from __future__ import annotations
import math
from enum   import Enum
from types  import SimpleNamespace

# third-party modules

# local modules
from idragon import dragon
from idragon.utils import (
    validate_type ,
    validate_enum ,
    validate_range,
)
from ..constants import (
    Unit      ,
    SpecialTag,
    AUTOID_PREFIX ,
    HHV2LHV,
)
from idragon import dragon

# ---------------------------------------------------------------------------- #
#                                 SOURCE SYSTEM                                #
# ---------------------------------------------------------------------------- #

class Fuel(str, Enum):
    
    ELECTRICITY     = "electricity"
    NATURALGAS      = "natural_gas"
    LPG             = "lpg"
    OIL             = "oil"
    BIOMASS         = "biomass"
    DISTRICTHEATING = "district_heating"
    DISTRICTCOOLING = "district_cooling"
    
    def __str__(self) -> str:
        return self.value
    
    def boiler_efficiency_to_hhv(self, efficiency:int|float) -> float:
        # 「건축물의 에너지절약설계기준」 에너지성능지표(EPI) 난방기기 효율 기타 고려사항 주7:
        # 가스보일러 HHV, 유류보일러 LHV.
        if self == Fuel.OIL:
            return efficiency * HHV2LHV[self.name].value
        return efficiency

    
    def to_dragon(self) -> dragon.Fuel:
        
        match self:
            case Fuel.ELECTRICITY:
                return dragon.Fuel.ELECTRICITY
            case Fuel.NATURALGAS:
                return dragon.Fuel.NATURALGAS
            case Fuel.LPG:
                return dragon.Fuel.PROPANE
            case Fuel.OIL:
                return dragon.Fuel.DIESEL
            case Fuel.BIOMASS:
                return dragon.Fuel.COAL
            case _:
                raise NotImplementedError(
                    f"Fuel {self.value} is not expected to be converted into dragon fuel."
                )

class SourceSystem:
    TYPE_MAPPER={}
    

class DXHeatPump(SourceSystem):
    
    SUPPORTED_FUELS = [
        Fuel.ELECTRICITY,
        Fuel.NATURALGAS ,
        Fuel.LPG        ,
    ]
    
    def __init__(self,
        name:str,
        fuel            :str|Fuel ,
        heating_cop     :int|float|None=None,
        cooling_cop     :int|float|None=None,
        heating_capacity:int|float|None=None,
        cooling_capacity:int|float|None=None,
        *,
        ID:str|None=None
        ) -> None:
        
        # user properties
        self.name = name
        
        # fundamental properties (w/ default values)
        self.fuel = Fuel(fuel)
        self.heating_cop      = 3.0  if heating_cop      is None else heating_cop
        self.cooling_cop      = 3.0  if cooling_cop      is None else cooling_cop
        self.heating_capacity = None if heating_capacity is None else heating_capacity
        self.cooling_capacity = None if cooling_capacity is None else cooling_capacity
        
        if self.heating_capacity == 0 and self.cooling_capacity == 0:
            raise ValueError("DXHeatPump must support heating or cooling.")

        # set default ID if not specified
        if ID is None:
            ID = f"{AUTOID_PREFIX.SOURCE_SYSTEM}AUTOID{hex(id(self))}"
        self.__ID = ID
    
    """ fundamental properties
    """
    
    @property
    def fuel(self) -> Fuel:
        return self.__fuel
    
    @fuel.setter
    @validate_enum(Fuel)
    def fuel(self, value: str) -> None:
        
        if value not in self.SUPPORTED_FUELS:
            raise ValueError(
                f"Unsupported fuel type for DXHeatPump: {value}. "
                f"Supported fuels are: {[str(f) for f in self.SUPPORTED_FUELS]}"
            )
        
        self.__fuel = Fuel(value)
    
    @property
    def heating_cop(self) -> int|float:
        return self.__heating_cop
    
    @heating_cop.setter
    @validate_range(min=math.nextafter(0,math.inf))
    @validate_type(int, float)
    def heating_cop(self, value: int|float) -> None:
        self.__heating_cop = value
    
    @property
    def cooling_cop(self) -> int|float:
        return self.__cooling_cop
    
    @cooling_cop.setter
    @validate_range(min=math.nextafter(0,math.inf))
    @validate_type(int, float)
    def cooling_cop(self, value: int|float) -> None:
        self.__cooling_cop = value
    
    @property
    def heating_capacity(self) -> int|float:
        return self.__heating_capacity
    
    @heating_capacity.setter
    @validate_range(min=0)
    @validate_type(int, float, allow_none=True)
    def heating_capacity(self, value: int|float) -> None:
        self.__heating_capacity = value
        
    @property
    def cooling_capacity(self) -> int|float:
        return self.__cooling_capacity
    
    @cooling_capacity.setter
    @validate_range(min=0)
    @validate_type(int, float, allow_none=True)
    def cooling_capacity(self, value: int|float) -> None:
        self.__cooling_capacity = value
        
    """ identity and equality
    """
    
    @property
    def ID(self) -> str:
        return self.__ID
    
    def __hash__(self) -> int:
        return hash(self.ID)
    
    def __eq__(self, other:DXHeatPump) -> bool:
        
        # type validation
        if not isinstance(other, DXHeatPump):
            raise TypeError(
                f"Cannot compare {type(self)} instance with {type(other)} instance"
            )
            
        # two direct-expansion heat pumps are equal if fuel, COPs, and capacities are equal
        return (self.fuel             == other.fuel            ) and\
               (self.heating_cop      == other.heating_cop     ) and\
               (self.cooling_cop      == other.cooling_cop     ) and\
               (self.heating_capacity == other.heating_capacity) and\
               (self.cooling_capacity == other.cooling_capacity)
    
    """ in-out
    """
    
    @staticmethod
    def from_json(
        input:SimpleNamespace
        ) -> DXHeatPump:
        
        return DXHeatPump(
            input.name,
            input.fuel_type,
            getattr(input, "cop_heating", None),
            getattr(input, "cop_cooling", None),
            getattr(input, "capacity_heating", None),
            getattr(input, "capacity_cooling", None),
            ID=input.id
        )
    
    def to_dragon(self) -> dragon.HeatPump:

        heatpump = dragon.HeatPump(
            self.ID,
            self.fuel.to_dragon(),
            self.heating_cop,
            self.cooling_cop,
            self.heating_capacity,
            self.cooling_capacity,
            net_rating=True,
        )

        # KS C 9306 / KS B ISO 15042: standard cooling (27 DB / 19 WB,
        # outdoor 35 DB / 24 WB) and heating (20 DB / 15 WB, outdoor 7 DB / 6 WB).
        # https://standard.go.kr/KSCI/standardIntro/getStandardSearchView.do?ksNo=KSC9306
        # Domestic certificate convention: net capacity and full rated input.
        # GHP COP is the combined gas (HHV) + electrical rating.
        # The actual installed indoor fan assumptions and outdoor auxiliaries are
        # separated after sizing, before Q2's composite EIR curves.
        # https://www.standard.go.kr/KSCI/standardIntro/getStandardSearchView.do?ksNo=KSBISO15042
        heatpump.heating_capacity, heatpump.heating_cop = heatpump.convert_rating("Heating", 20, 7, 6)
        heatpump.cooling_capacity, heatpump.cooling_cop = heatpump.convert_rating("Cooling", 19, 35, 24)

        return heatpump
        
    """ representation
    """
    
    def __str__(self) -> str:
        
        # formatting capacity
        heating_cap_str = f"{self.heating_capacity*Unit.W_TO_KW:4,.1f}kW" if self.heating_capacity is not None else "autosize"
        cooling_cap_str = f"{self.cooling_capacity*Unit.W_TO_KW:4,.1f}kW" if self.cooling_capacity is not None else "autosize"
        
        return (
            f"{self.fuel} DXHeatPump {self.name} (ID={self.ID})\n"
            f"\t- heating capacity={heating_cap_str}, COP={self.heating_cop:4.2f}\n"
            f"\t- cooling capacity={cooling_cap_str}, COP={self.cooling_cop:4.2f}"
        )
    
    def __repr__(self) -> str:
        return f"<DXHeatPump {self.name} (ID={self.ID}) at {hex(id(self))}>"
    

class HydronicHeatPump(SourceSystem):
    
    def __init__(self,
        name:str,
        heating_cop     :int|float|None=None,
        cooling_cop     :int|float|None=None,
        heating_capacity:int|float|None=None,
        cooling_capacity:int|float|None=None,
        *,
        ID:str|None=None,
        ) -> None:
        
        # user properties
        self.name = name
        
        # fundamental properties (w/ default values)
        self.heating_cop      = 3.5  if heating_cop      is None else heating_cop
        self.cooling_cop      = 3.5  if cooling_cop      is None else cooling_cop
        self.heating_capacity = None if heating_capacity is None else heating_capacity
        self.cooling_capacity = None if cooling_capacity is None else cooling_capacity
        
        # set default ID if not specified
        if ID is None:
            ID = f"{AUTOID_PREFIX.SOURCE_SYSTEM}AUTOID{hex(id(self))}"
        self.__ID = ID
    
    """ fundamental properties
    """
    
    @property
    def heating_cop(self) -> int|float:
        return self.__heating_cop
    
    @heating_cop.setter
    @validate_range(min=math.nextafter(1,math.inf))
    @validate_type(int, float)
    def heating_cop(self, value:int|float) -> None:
        self.__heating_cop = value
    
    @property
    def cooling_cop(self) -> int|float:
        return self.__cooling_cop
    
    @cooling_cop.setter
    @validate_range(min=math.nextafter(0,math.inf))
    @validate_type(int, float)
    def cooling_cop(self, value:int|float) -> None:
        self.__cooling_cop = value
    
    @property
    def heating_capacity(self) -> int|float|None:
        return self.__heating_capacity
    
    @heating_capacity.setter
    @validate_range(min=math.nextafter(0,math.inf))
    @validate_type(int, float, allow_none=True)
    def heating_capacity(self, value:int|float|None) -> None:
        self.__heating_capacity = value
    
    @property
    def cooling_capacity(self) -> int|float|None:
        return self.__cooling_capacity
    
    @cooling_capacity.setter
    @validate_range(min=math.nextafter(0,math.inf))
    @validate_type(int, float, allow_none=True)
    def cooling_capacity(self, value:int|float|None) -> None:
        self.__cooling_capacity = value
    
    """ identity and equality
    """
    
    @property
    def ID(self) -> str:
        return self.__ID
    
    def __hash__(self) -> int:
        return hash(self.ID)
    
    def __eq__(self, other:HydronicHeatPump) -> bool:
        
        # type validation
        if not isinstance(other, type(self)):
            raise TypeError(
                f"Cannot compare {type(self)} instance with {type(other)} instance"
            )
        
        return (self.heating_cop      == other.heating_cop     ) and\
               (self.cooling_cop      == other.cooling_cop     ) and\
               (self.heating_capacity == other.heating_capacity) and\
               (self.cooling_capacity == other.cooling_capacity)
    
    """ in-out
    """
    
    @classmethod
    def from_json(cls,
        input:SimpleNamespace,
        ) -> HydronicHeatPump:
        
        return cls(
            input.name,
            input.cop_heating,
            input.cop_cooling,
            input.capacity_heating,
            input.capacity_cooling,
            ID=input.id,
        )
    
    """ representation
    """
    
    def __str__(self) -> str:
        
        # formatting capacity
        default_cap_str = "autosize" if isinstance(self, AirSourceHeatPump) else "unspecified"
        heating_cap_str = f"{self.heating_capacity*Unit.W_TO_KW:4,.1f}kW" if self.heating_capacity is not None else default_cap_str
        cooling_cap_str = f"{self.cooling_capacity*Unit.W_TO_KW:4,.1f}kW" if self.cooling_capacity is not None else default_cap_str
        
        return (
            f"{type(self).__name__} {self.name} (ID={self.ID})\n"
            f"\t- heating capacity={heating_cap_str}, COP={self.heating_cop:4.2f}\n"
            f"\t- cooling capacity={cooling_cap_str}, COP={self.cooling_cop:4.2f}"
        )
    
    def __repr__(self) -> str:
        return f"<{type(self).__name__} {self.name} (ID={self.ID}) at {hex(id(self))}>"


class AirSourceHeatPump(HydronicHeatPump):
    
    def to_dragon(self) -> dragon.AirSourceHeatPump:

        heatpump = dragon.AirSourceHeatPump(
            self.ID,
            self.heating_cop,
            self.cooling_cop,
            self.heating_capacity,
            self.cooling_capacity,
        )

        # KEA high-efficiency air-to-water heat pump rating conditions:
        # cooling A35/W7; heating A7/W45.
        # https://www.law.go.kr/LSW/flDownload.do?bylClsCd=200201&flSeq=155582041#page=248
        # The existing iDragon temperature curves are already normalized at these temperatures.
        # iDragon handles the EP-specific full-load defrost correction.
        heatpump.heating_capacity, heatpump.heating_cop = heatpump.convert_heating_rating(45, 7)
        return heatpump


class WaterSourceHeatPump(HydronicHeatPump):
    
    def to_dragon(self) -> dragon.WaterSourceHeatPump:
        
        return dragon.WaterSourceHeatPump(
            self.ID,
            self.heating_cop,
            self.cooling_cop,
            self.heating_capacity,
            self.cooling_capacity,
        )


class GroundSourceHeatPump(HydronicHeatPump):
    
    def to_dragon(self) -> dragon.GroundSourceHeatPump:
        
        return dragon.GroundSourceHeatPump(
            self.ID,
            self.heating_cop,
            self.cooling_cop,
            self.heating_capacity,
            self.cooling_capacity,
        )


class CompressorType(str, Enum):
    
    TURBO         = "turbo"
    SCREW         = "screw"
    RECIPROCATING = "reciprocating"
    
    def __str__(self) -> str:
        return self.value
    
    def to_dragon(self) -> dragon.CompressorType:
        return dragon.CompressorType(self.value)
    
    
class CoolingTowerType(str, Enum):
    
    CLOSED = "closed"
    OPEN   = "open"
    
    def __str__(self) -> str:
        return self.value
    
    
class CoolingTowerControl(str, Enum):
    
    SINGLESPEED = "single-speed"
    TWOSPEED    = "two-speed"
    
    def __str__(self) -> str:
        return self.value


class Chiller(SourceSystem):
    
    def __init__(self,
        name:str     ,
        compressor_type      :str|CompressorType,
        coolingtower_type    :str|CoolingTowerType|None=None,
        coolingtower_control :str|CoolingTowerControl|None=None,
        cop     :int|float|None=None,
        capacity:int|float|None=None,
        coolingtower_capacity:int|float|None=None,
        *,
        condenser_type:str="water",
        ID:str|None=None,
        ) -> None:
        
        # user properties
        self.name = name
        
        # fundamental properties
        self.condenser_type = condenser_type
        default_cop = 3.02 if self.condenser_type == "air" else 3.0
        self.cop             = default_cop if cop is None else cop
        self.capacity        = None if capacity is None else capacity
        self.compressor_type = compressor_type
        
        # secondary source system (cooling tower) properties
        self.coolingtower_type     = coolingtower_type
        self.coolingtower_control  = coolingtower_control
        self.coolingtower_capacity = None if coolingtower_capacity is None else coolingtower_capacity
        
        # set default ID if not specified
        if ID is None:
            ID = f"{AUTOID_PREFIX.SOURCE_SYSTEM}AUTOID{hex(id(self))}"
        self.__ID = ID
         
    """ fundamental properties
    """
    
    @property
    def cop(self) -> int|float:
        return self.__cop
    
    @cop.setter
    @validate_range(min=math.nextafter(0,math.inf))
    @validate_type(int, float)
    def cop(self, value:int|float) -> None:
        self.__cop = value
    
    @property
    def capacity(self) -> int|float|None:
        return self.__capacity
    
    @capacity.setter
    @validate_range(min=math.nextafter(0,math.inf))
    @validate_type(int, float, allow_none=True)
    def capacity(self, value:int|float|None) -> None:
        self.__capacity = value
        
    @property
    def compressor_type(self) -> str:
        return str(self.__compressor_type)
    
    @compressor_type.setter
    @validate_enum(CompressorType)
    def compressor_type(self, value:str|CompressorType) -> None:
        self.__compressor_type = CompressorType(value)
    
    @property
    def condenser_type(self) -> str:
        return self.__condenser_type
    
    @condenser_type.setter
    @validate_enum("air", "water")
    def condenser_type(self, value:str) -> None:
        
        if value == "air":
            self.__coolingtower_type     = None
            self.__coolingtower_control  = None
            self.__coolingtower_capacity = None
        
        self.__condenser_type = value
    
    @property
    def coolingtower_type(self) -> str|None:
        return str(self.__coolingtower_type) if self.__coolingtower_type is not None else None
    
    @coolingtower_type.setter
    @validate_enum(CoolingTowerType, None)
    def coolingtower_type(self, value:str|CoolingTowerType|None) -> None:
        
        is_required = self.condenser_type == "water"
        
        if not is_required and (value is not None):
            raise ValueError(
                "The coolingtower_type property is not required for an air-cooled chiller"
            )
        
        if is_required and (value is None):
            raise ValueError(
                "The coolingtower_type property is required for a water-cooled chiller"
            )
        
        self.__coolingtower_type = CoolingTowerType(value) if value is not None else None
        
    @property
    def coolingtower_capacity(self) -> int|float|None:
        return self.__coolingtower_capacity
    
    @coolingtower_capacity.setter
    @validate_range(min=math.nextafter(0,math.inf))
    @validate_type(int, float, allow_none=True)
    def coolingtower_capacity(self, value:int|float|None) -> None:
        
        if (self.condenser_type == "air") and (value is not None):
            raise ValueError(
                "The coolingtower_capacity property is not required for an air-cooled chiller"
            )
        
        self.__coolingtower_capacity = value
        
    @property
    def coolingtower_control(self) -> str|None:
        return str(self.__coolingtower_control) if self.__coolingtower_control is not None else None
    
    @coolingtower_control.setter
    @validate_enum(CoolingTowerControl, None)
    def coolingtower_control(self, value:str|CoolingTowerControl|None) -> None:
        
        is_required = self.condenser_type == "water"
        
        if not is_required and (value is not None):
            raise ValueError(
                "The coolingtower_control property is not required for an air-cooled chiller"
            )
        
        if is_required and (value is None):
            raise ValueError(
                "The coolingtower_control property is required for a water-cooled chiller"
            )
        
        self.__coolingtower_control = CoolingTowerControl(value) if value is not None else None
    
    """ identity and equality
    """
    
    @property
    def ID(self) -> str:
        return self.__ID
    
    def __hash__(self) -> int:
        return hash(self.ID)
    
    def __eq__(self, other:Chiller) -> bool:
        
        # type validation
        if not isinstance(other, Chiller):
            raise TypeError(
                f"Cannot compare {type(self)} instance with {type(other)} instance"
            )
            
        # two chillers are equal if all fundamental properties are equal
        return (self.cop             == other.cop            ) and\
               (self.capacity        == other.capacity       ) and\
               (self.compressor_type == other.compressor_type) and\
               (self.condenser_type  == other.condenser_type ) and\
               (self.coolingtower_type     == other.coolingtower_type    ) and\
               (self.coolingtower_capacity == other.coolingtower_capacity) and\
               (self.coolingtower_control  == other.coolingtower_control )
    
    """ in-out
    """
        
    @staticmethod
    def from_json(
        input:SimpleNamespace
    ) -> Chiller:
        
        required_fields = (
            "id", "name", "compressor_type", "condenser_type",
            "cop_cooling", "capacity_cooling",
        )
        missing_fields = [field for field in required_fields if not hasattr(input, field)]
        if missing_fields:
            raise ValueError(
                f"Chiller requires {', '.join(missing_fields)}."
            )
        
        coolingtower_fields = (
            "coolingtower_type", "coolingtower_control", "coolingtower_capacity",
        )
        if input.condenser_type == "water":
            missing_fields = [field for field in coolingtower_fields if not hasattr(input, field)]
            if missing_fields:
                raise ValueError(
                    f"Chiller {input.id!r} requires "
                    f"{', '.join(missing_fields)} when condenser_type is water."
                )
        
        elif input.condenser_type == "air":
            supplied_fields = [field for field in coolingtower_fields if hasattr(input, field)]
            if supplied_fields:
                raise ValueError(
                    f"Chiller {input.id!r}: {', '.join(supplied_fields)} must be omitted "
                    "when condenser_type is air."
                )
        
        else:
            raise ValueError(
                f"Invalid value {input.condenser_type!r} for condenser_type. Allowed values: air,water"
            )
        
        return Chiller(
            input.name,
            input.compressor_type,
            getattr(input, "coolingtower_type", None),
            getattr(input, "coolingtower_control", None),
            input.cop_cooling,
            input.capacity_cooling,
            getattr(input, "coolingtower_capacity", None),
            condenser_type=input.condenser_type,
            ID=input.id,
        )
    
    def to_dragon(self) -> dragon.Chiller:
        
        coolingtower = None
        
        if self.condenser_type == "water":
            coolingtower_name = f"CoolingTower_for_{self.ID}"
            
            match (self.coolingtower_type, self.coolingtower_control):
                case (CoolingTowerType.OPEN, CoolingTowerControl.SINGLESPEED):
                    coolingtower = dragon.OpenSingleSpeedCoolingTower(
                        coolingtower_name,
                        self.coolingtower_capacity,
                    )
                case (CoolingTowerType.OPEN, CoolingTowerControl.TWOSPEED):
                    coolingtower = dragon.OpenTwoSpeedCoolingTower(
                        coolingtower_name,
                        self.coolingtower_capacity,
                    )
                case (CoolingTowerType.CLOSED, CoolingTowerControl.SINGLESPEED):
                    coolingtower = dragon.ClosedSingleSpeedCoolingTower(
                        coolingtower_name,
                        self.coolingtower_capacity,
                    )
                case (CoolingTowerType.CLOSED, CoolingTowerControl.TWOSPEED):
                    coolingtower = dragon.ClosedTwoSpeedCoolingTower(
                        coolingtower_name,
                        self.coolingtower_capacity,
                    )
                case _:
                    raise ValueError(
                        "Cooling tower type and control are required for a water-cooled chiller"
                    )
        
        dragonized_chiller = dragon.Chiller(
            self.ID,
            self.cop,
            self.capacity,
            CompressorType(self.compressor_type).to_dragon(),
            coolingtower,
            condenser_type=self.condenser_type,
        )
        
        # Domestic representative test point for a water-cooled chiller:
        # chilled water outlet 7 C, condenser water inlet 32 C.
        # https://worldenergy.co.kr/wp-content/uploads/2021/06/월드에너지카탈로그터보냉동기_2021.06.pdf#page=9
        # Air-cooled rating: chilled water outlet 7 C, outdoor DB 35 C.
        # Reuse the already-normalized Q1 iDragon curves, without imposing an
        # EP reference temperature or copying any curve coefficients here.
        dragonized_chiller.capacity, dragonized_chiller.cop = dragonized_chiller.convert_rating(
            7, 35 if self.condenser_type == "air" else 32,
        )
        return dragonized_chiller
    
    """ representation
    """
    
    def __str__(self) -> str:
        
        # formatting capacity
        chiller_cap_str = f"{self.capacity*Unit.W_TO_KW:4,.1f}kW" if self.capacity is not None else "autosize"
        
        text = (
            f"Electric Chiller {self.name} (ID={self.ID})\n"
            f"\t- capacity={chiller_cap_str}, COP={self.cop:4.2f}, condenser={self.condenser_type}"
        )
        
        if self.condenser_type == "water":
            coolingtower_cap_str = f"{self.coolingtower_capacity*Unit.W_TO_KW:4,.1f}kW" if self.coolingtower_capacity is not None else "autosize"
            text += (
                f"\n\t- connected cooling tower ({coolingtower_cap_str}): "
                f"{self.coolingtower_type} type, {self.coolingtower_control} controlled"
            )
        
        return text
    
    def __repr__(self) -> str:
        return f"<Chiller {self.name} (ID={self.ID}) at {hex(id(self))}>"
    
    
class AbsorptionChiller(SourceSystem):
    
    SUPPORTED_BOILER_FUELS = [
        Fuel.NATURALGAS,
        Fuel.LPG       ,
        Fuel.OIL       ,
        Fuel.DISTRICTHEATING,
    ]
    
    def __init__(self,
        name:str     ,
        cop     :int|float|None=None,
        capacity:int|float|None=None,
        boiler_fuel      :str|Fuel|None=None,
        boiler_efficiency:int|float|None=None,
        *,
        ID:str|None=None
        ) -> None:

        # user properties
        self.name = name

        # fundamental properties
        self.cop      = 0.9  if cop      is None else cop
        self.capacity = None if capacity is None else capacity

        # heat source properties
        if boiler_fuel is None:
            boiler_fuel = "natural_gas"
        self.boiler_fuel = Fuel(boiler_fuel)

        if self.boiler_fuel == Fuel.DISTRICTHEATING:
            self.boiler_efficiency = None
        else:
            self.boiler_efficiency = boiler_efficiency

        # set default ID if not specified
        if ID is None:
            ID = f"{AUTOID_PREFIX.SOURCE_SYSTEM}AUTOID{hex(id(self))}"
        self.__ID = ID
    
    """ fundamental properties
    """
    
    @property
    def cop(self) -> int|float:
        return self.__cop
    
    @cop.setter
    @validate_range(min=math.nextafter(0,math.inf))
    @validate_type(int, float)
    def cop(self, value: int|float) -> None:
        self.__cop = value
    
    @property
    def capacity(self) -> int|float:
        return self.__capacity
    
    @capacity.setter
    @validate_range(min=math.nextafter(0,math.inf))
    @validate_type(int, float, allow_none=True)
    def capacity(self, value: int|float) -> None:
        self.__capacity = value
    
    @property
    def boiler_efficiency(self) -> int|float|None:
        return self.__boiler_efficiency

    @boiler_efficiency.setter
    @validate_range(min=math.nextafter(0,math.inf), max=1)
    @validate_type(int, float, allow_none=True)
    def boiler_efficiency(self, value: int|float|None) -> None:

        if isinstance(value, bool):
            raise TypeError("boiler_efficiency must be a number, not bool.")

        self.__boiler_efficiency = value
        
    @property
    def boiler_fuel(self) -> Fuel:
        return self.__boiler_fuel
    
    @boiler_fuel.setter
    @validate_enum(Fuel)
    def boiler_fuel(self, value: str) -> None:
        if value not in self.SUPPORTED_BOILER_FUELS:
            raise ValueError(
                f"Unsupported fuel type for AbsorptionChiller boiler: {value}. "
                f"Supported fuels are: {[str(f) for f in self.SUPPORTED_BOILER_FUELS]}"
            )
        
        self.__boiler_fuel = Fuel(value)
        
    """ identity and equality
    """
    
    @property
    def ID(self) -> str:
        return self.__ID
    
    def __hash__(self) -> int:
        return hash(self.ID)
    
    def __eq__(self, other:AbsorptionChiller) -> bool:

        # type validation
        if not isinstance(other, AbsorptionChiller):
            raise TypeError(
                f"Cannot compare {type(self)} instance with {type(other)} instance"
            )

        # two chillers are equal if all fundamental properties are equal
        return (self.cop               == other.cop              ) and\
               (self.capacity          == other.capacity         ) and\
               (self.boiler_fuel        == other.boiler_fuel     ) and\
               (self.boiler_efficiency == other.boiler_efficiency)
    
    """ in-out
    """
    
    @staticmethod
    def from_json(
        input:SimpleNamespace
    ) -> AbsorptionChiller:

        return AbsorptionChiller(
            input.name,
            getattr(input,"cop_cooling", None),
            getattr(input,"capacity_cooling", None),
            input.fuel_type,
            getattr(input,"boiler_efficiency", None),
            ID=input.id
        )
        
    def to_dragon(self) -> dragon.DirectFiredAbsorptionChiller|dragon.HotWaterAbsorptionChiller:

        coolingtower = dragon.OpenSingleSpeedCoolingTower(
            f"CoolingTower_for_{self.ID}",
            self.capacity,
        )

        if self.boiler_fuel == Fuel.DISTRICTHEATING:

            heatsource = dragon.DistrictHeating(f"DistrictHeating_for_{self.ID}")

            return dragon.HotWaterAbsorptionChiller(
                self.ID,
                self.cop     ,
                self.capacity,
                heatsource   ,
                coolingtower ,
            )

        # Direct-fired absorption cooling COP: HHV per Korean high-efficiency test.
        # https://www.law.go.kr/LSW/flDownload.do?flSeq=155582041#page=5
        # Apply external boiler efficiency only to a heat-driven COP.
        efficiency = 1.0 if self.boiler_efficiency is None else self.boiler_fuel.boiler_efficiency_to_hhv(self.boiler_efficiency)

        boiler = dragon.Boiler(
            f"Boiler_for_{self.ID}",
            self.boiler_fuel.to_dragon(),
            efficiency,
        )

        return dragon.DirectFiredAbsorptionChiller(
            self.ID,
            self.cop * efficiency,
            self.capacity,
            boiler       ,
            coolingtower ,
        )
    
    """ representation
    """
    
    def __str__(self) -> str:

        # formatting capacity
        cap_str = f"{self.capacity*Unit.W_TO_KW:4,.1f}kW" if self.capacity is not None else "autosize"

        if self.boiler_fuel == Fuel.DISTRICTHEATING:
            heat_str = f"\t- heat source={self.boiler_fuel}"
        elif self.boiler_efficiency is None:
            heat_str = f"\t- fuel={self.boiler_fuel}"
        else:
            heat_str = (
                f"\t- fuel={self.boiler_fuel}, "
                f"external boiler efficiency={self.boiler_efficiency}"
            )

        return (
            f"AbsorptionChiller {self.name} (ID={self.ID})\n"
            f"\t- capacity={cap_str}, COP={self.cop:4.2f}\n"
            f"{heat_str}"
        )
    
    def __repr__(self) -> str:
        return f"<AbsorptionChiller {self.name} (ID={self.ID}) at {hex(id(self))}>"


class AbsorptionChillerHeater(AbsorptionChiller):

    SUPPORTED_BOILER_FUELS = [
        Fuel.NATURALGAS,
        Fuel.LPG       ,
        Fuel.OIL       ,
    ]

    def __init__(self,
        name:str,
        cop               :int|float|None=None,
        capacity          :int|float|None=None,
        boiler_fuel       :str|Fuel|None=None,
        heating_efficiency:int|float|None=None,
        heating_capacity  :int|float|None=None,
        *,
        ID:str|None=None,
        ) -> None:

        super().__init__(name, cop, capacity, boiler_fuel, ID=ID)

        # heating properties
        self.heating_efficiency = 0.85 if heating_efficiency is None else heating_efficiency
        self.heating_capacity   = heating_capacity

    """ fundamental properties
    """

    @property
    def heating_efficiency(self) -> int|float:
        return self.__heating_efficiency

    @heating_efficiency.setter
    @validate_type(int, float)
    @validate_range(min=math.nextafter(0,math.inf), max=1)
    def heating_efficiency(self, value:int|float) -> None:

        if isinstance(value, bool):
            raise TypeError("heating_efficiency must be a number, not bool.")

        if not math.isfinite(value):
            raise ValueError("heating_efficiency must be finite.")

        self.__heating_efficiency = value

    @property
    def heating_capacity(self) -> int|float|None:
        return self.__heating_capacity

    @heating_capacity.setter
    @validate_type(int, float, allow_none=True)
    @validate_range(min=math.nextafter(0,math.inf))
    def heating_capacity(self, value:int|float|None) -> None:

        if isinstance(value, bool):
            raise TypeError("heating_capacity must be a number, not bool.")

        if value is not None and not math.isfinite(value):
            raise ValueError("heating_capacity must be finite.")

        self.__heating_capacity = value

    """ identity and equality
    """

    def __hash__(self) -> int:
        return hash(self.ID)

    def __eq__(self, other:AbsorptionChillerHeater) -> bool:

        if not isinstance(other, AbsorptionChillerHeater):
            raise TypeError(
                f"Cannot compare {type(self)} instance with {type(other)} instance"
            )

        return super().__eq__(other) and\
               (self.heating_efficiency == other.heating_efficiency) and\
               (self.heating_capacity   == other.heating_capacity  )

    """ in-out
    """

    @staticmethod
    def from_json(
        input:SimpleNamespace
        ) -> AbsorptionChillerHeater:

        return AbsorptionChillerHeater(
            input.name,
            getattr(input, "cop_cooling"       , None),
            getattr(input, "capacity_cooling"  , None),
            input.fuel_type,
            getattr(input, "heating_efficiency", None),
            getattr(input, "capacity_heating"  , None),
            ID=input.id,
        )

    def to_dragon(self) -> dragon.DirectFiredAbsorptionChiller:

        # Cooling COP follows the absorption chiller rule; heating efficiency
        # follows the boiler fuel convention (oil: LHV -> HHV).
        chiller = super().to_dragon()
        chiller.heatsource.efficiency = self.boiler_fuel.boiler_efficiency_to_hhv(self.heating_efficiency)
        chiller.heatsource.capacity   = self.heating_capacity

        return chiller

    """ representation
    """

    def __str__(self) -> str:

        heating_cap_str = f"{self.heating_capacity*Unit.W_TO_KW:4,.1f}kW" if self.heating_capacity is not None else "autosize"
        cooling_cap_str = f"{self.capacity*Unit.W_TO_KW:4,.1f}kW" if self.capacity is not None else "autosize"

        return (
            f"AbsorptionChillerHeater {self.name} (ID={self.ID})\n"
            f"\t- fuel={self.boiler_fuel}\n"
            f"\t- heating capacity={heating_cap_str}, eff.={self.heating_efficiency*Unit.FRACTION_TO_PERCENT:.1f}%\n"
            f"\t- cooling capacity={cooling_cap_str}, COP={self.cop:4.2f}"
        )

    def __repr__(self) -> str:
        return f"<AbsorptionChillerHeater {self.name} (ID={self.ID}) at {hex(id(self))}>"

    
class DistrictHeating(SourceSystem):
    
    def __init__(self,
        name:str,
        *,
        ID:str|None=None
        ) -> None:
        
        # user properties
        self.name = name
        
        # set default ID if not specified
        if ID is None:
            ID = f"{AUTOID_PREFIX.SOURCE_SYSTEM}AUTOID{hex(id(self))}"
        self.__ID = ID
    
    """ identity and equality
    """
    
    @property
    def ID(self) -> str:
        return self.__ID
    
    def __hash__(self) -> int:
        return hash(self.ID)
    
    def __eq__(self, other:DistrictHeating) -> bool:
        
        # type validation
        if not isinstance(other, DistrictHeating):
            raise TypeError(
                f"Cannot compare {type(self)} instance with {type(other)} instance"
            )
            
        # two district heating systems are always equal
        return True
    
    """ in-out
    """
    
    @staticmethod
    def from_json(
        input:SimpleNamespace
    ) -> DistrictHeating:
    
        return DistrictHeating(
            input.name,
            ID=input.id
        )
    
    def to_dragon(self):
        
        return dragon.DistrictHeating(
            self.ID,
        )
        
    """ representation
    """

    def __str__(self) -> str:
        
        return f"District-heating system {self.name} (ID={self.ID})"
    
    def __repr__(self) -> str:
        return f"<DistrictHeating {self.name} (ID={self.ID}) at {hex(id(self))}>"
    
    
class DistrictCooling(SourceSystem):
    
    def __init__(self,
        name:str,
        *,
        ID:str|None=None
        ) -> None:
        
        # user properties
        self.name = name
        
        # set default ID if not specified
        if ID is None:
            ID = f"{AUTOID_PREFIX.SOURCE_SYSTEM}AUTOID{hex(id(self))}"
        self.__ID = ID
    
    """ identity and equality
    """
    
    @property
    def ID(self) -> str:
        return self.__ID
    
    def __hash__(self) -> int:
        return hash(self.ID)
    
    def __eq__(self, other:DistrictCooling) -> bool:
        
        # type validation
        if not isinstance(other, DistrictCooling):
            raise TypeError(
                f"Cannot compare {type(self)} instance with {type(other)} instance"
            )
            
        # two district cooling systems are always equal
        return True
    
    """ in-out
    """
    
    @staticmethod
    def from_json(
        input:SimpleNamespace
    ) -> DistrictCooling:
    
        return DistrictCooling(
            input.name,
            ID=input.id
        )
    
    def to_dragon(self):
        
        return dragon.DistrictCooling(
            self.ID,
        )        
        
    """ representation
    """

    def __str__(self) -> str:
        
        return f"District-cooling system {self.name} (ID={self.ID})"
    
    def __repr__(self) -> str:
        return f"<DistrictCooling {self.name} (ID={self.ID}) at {hex(id(self))}>"
    

class Boiler(SourceSystem):
    
    SUPPORTED_FUELS = [
        Fuel.ELECTRICITY,
        Fuel.NATURALGAS ,
        Fuel.LPG        ,
        Fuel.OIL        ,
        Fuel.BIOMASS    ,
    ]
    
    def __init__(self,
        name:str,
        fuel           :str|Fuel ,
        efficiency     :int|float|None=None,
        capacity       :int|float|None=None,
        *,
        ID:str|None=None
    ) -> Boiler:
        
        # user properties
        self.name = name
        
        # fundamental properties        
        self.fuel            = Fuel(fuel)
        self.capacity        = None if capacity   is None else capacity
        self.efficiency      = 0.85 if efficiency is None else efficiency
        
        # set default ID if not specified
        if ID is None:
            ID = f"{AUTOID_PREFIX.SOURCE_SYSTEM}AUTOID{hex(id(self))}"
        self.__ID = ID
    
    """ fundamental properties
    """
    
    @property
    def fuel(self) -> Fuel:
        return self.__fuel
    
    @fuel.setter
    @validate_enum(Fuel)
    def fuel(self, value: str) -> None:
        
        if value not in self.SUPPORTED_FUELS:
            raise ValueError(
                f"Unsupported fuel type for Boiler: {value}. "
                f"Supported fuels are: {[str(f) for f in self.SUPPORTED_FUELS]}"
            )
        
        self.__fuel = value
    
    @property
    def efficiency(self) -> int|float:
        return self.__efficiency
    
    @efficiency.setter
    @validate_range(min=math.nextafter(0,math.inf), max=1)
    @validate_type(int, float)
    def efficiency(self, value: int|float) -> None:
        self.__efficiency = value
    
    @property
    def capacity(self) -> int|float:
        return self.__capacity
    
    @capacity.setter
    @validate_range(min=math.nextafter(0,math.inf))
    @validate_type(int, float, allow_none=True)
    def capacity(self, value: int|float) -> None:
        self.__capacity = value
    
    """ identity and equality
    """
    
    @property
    def ID(self) -> str:
        return self.__ID
    
    def __hash__(self) -> int:
        return hash(self.ID)
    
    def __eq__(self, other:Boiler) -> bool:
        
        # type validation
        if not isinstance(other, Boiler):
            raise TypeError(
                f"Cannot compare {type(self)} instance with {type(other)} instance"
            )
            
        # two boilers are equal if all fundamental properties are equal
        return (self.fuel            == other.fuel           ) and\
               (self.efficiency      == other.efficiency     ) and\
               (self.capacity        == other.capacity       ) 
    
    """ in-out
    """
    
    @staticmethod
    def from_json(
        input:SimpleNamespace
    ) -> Boiler:
        
        return Boiler(
            input.name,
            input.fuel_type       ,
            getattr(input,"efficiency", None),
            getattr(input,"capacity_heating", None),
            ID = input.id
        )
        
    def to_dragon(self) -> dragon.Boiler:
        
        return dragon.Boiler(
            self.ID,
            Fuel(self.fuel).to_dragon(),
            self.fuel.boiler_efficiency_to_hhv(self.efficiency),
            self.capacity  ,
            pump_efficiency=0.9,
        )
        
    """ representation
    """
    
    def __str__(self) -> str:
        
        
        # formatting capacity 
        cap_str = f"{self.capacity*Unit.W_TO_KW:4,.1f}kW" if self.capacity is not None else "autosize"
        
        return (
            f"{self.fuel} Boiler {self.name} (ID={self.ID})\n"
            f"\t- capacity={cap_str}, eff.={self.efficiency*Unit.FRACTION_TO_PERCENT:.1f}%"
        )
    
    def __repr__(self) -> str:
        return f"<Boiler {self.name} (ID={self.ID}) at {hex(id(self))}>"


class SteamBoiler(SourceSystem):
    
    SUPPORTED_FUELS = [
        Fuel.ELECTRICITY,
        Fuel.NATURALGAS ,
        Fuel.LPG        ,
        Fuel.OIL        ,
        Fuel.BIOMASS    ,
    ]
    
    def __init__(self,
        name:str,
        fuel           :str|Fuel ,
        efficiency     :int|float|None=None,
        capacity       :int|float|None=None,
        *,
        ID:str|None=None
    ) -> SteamBoiler:
        
        # user properties
        self.name = name
        
        # fundamental properties        
        self.fuel            = Fuel(fuel)
        self.capacity        = None if capacity   is None else capacity
        self.efficiency      = 0.85 if efficiency is None else efficiency
        
        # set default ID if not specified
        if ID is None:
            ID = f"{AUTOID_PREFIX.SOURCE_SYSTEM}AUTOID{hex(id(self))}"
        self.__ID = ID
    
    """ fundamental properties
    """
    
    @property
    def fuel(self) -> Fuel:
        return self.__fuel
    
    @fuel.setter
    @validate_enum(Fuel)
    def fuel(self, value: str) -> None:
        
        if value not in self.SUPPORTED_FUELS:
            raise ValueError(
                f"Unsupported fuel type for SteamBoiler: {value}. "
                f"Supported fuels are: {[str(f) for f in self.SUPPORTED_FUELS]}"
            )
        
        self.__fuel = value
    
    @property
    def efficiency(self) -> int|float:
        return self.__efficiency
    
    @efficiency.setter
    @validate_range(min=math.nextafter(0,math.inf), max=1)
    @validate_type(int, float)
    def efficiency(self, value: int|float) -> None:
        self.__efficiency = value
    
    @property
    def capacity(self) -> int|float:
        return self.__capacity
    
    @capacity.setter
    @validate_range(min=math.nextafter(0,math.inf))
    @validate_type(int, float, allow_none=True)
    def capacity(self, value: int|float) -> None:
        self.__capacity = value
    
    """ identity and equality
    """
    
    @property
    def ID(self) -> str:
        return self.__ID
    
    def __hash__(self) -> int:
        return hash(self.ID)
    
    def __eq__(self, other:SteamBoiler) -> bool:
        
        # type validation
        if not isinstance(other, SteamBoiler):
            raise TypeError(
                f"Cannot compare {type(self)} instance with {type(other)} instance"
            )
            
        # two boilers are equal if all fundamental properties are equal
        return (self.fuel            == other.fuel           ) and\
               (self.efficiency      == other.efficiency     ) and\
               (self.capacity        == other.capacity       ) 
    
    """ in-out
    """
    
    @staticmethod
    def from_json(
        input:SimpleNamespace
    ) -> SteamBoiler:
        
        return SteamBoiler(
            input.name,
            input.fuel_type       ,
            getattr(input,"efficiency", None),
            getattr(input,"capacity_heating", None),
            ID = input.id
        )
        
    def to_dragon(self) -> dragon.SteamBoiler:
        
        return dragon.SteamBoiler(
            self.ID,
            Fuel(self.fuel).to_dragon(),
            self.fuel.boiler_efficiency_to_hhv(self.efficiency),
            self.capacity  ,
            pump_efficiency=0.9,
        )
        
    """ representation
    """
    
    def __str__(self) -> str:
        
        
        # formatting capacity 
        cap_str = f"{self.capacity*Unit.W_TO_KW:4,.1f}kW" if self.capacity is not None else "autosize"
        
        return (
            f"{self.fuel} SteamBoiler {self.name} (ID={self.ID})\n"
            f"\t- capacity={cap_str}, eff.={self.efficiency*Unit.FRACTION_TO_PERCENT:.1f}%"
        )
    
    def __repr__(self) -> str:
        return f"<SteamBoiler {self.name} (ID={self.ID}) at {hex(id(self))}>"


class SolarThermalCollector(SourceSystem):

    def __init__(self,
        name:str,
        area      :int|float, # gross area per collector [m2]
        efficiency:int|float, # reference-day gain / irradiation [-]
        azimuth   :int|float, # counter-clockwise from north
        tilt      :int|float,
        *,
        ID:str|None=None
        ) -> None:

        # user properties
        self.name = name

        # fundamental properties
        self.area       = area
        self.efficiency = efficiency
        self.azimuth    = azimuth
        self.tilt       = tilt

        # set default ID if not specified
        if ID is None:
            ID = f"{AUTOID_PREFIX.SOURCE_SYSTEM}AUTOID{hex(id(self))}"
        self.__ID = ID

    """ fundamental properties
    """

    @property
    def area(self) -> int|float:
        return self.__area

    @area.setter
    @validate_range(min=math.nextafter(0,math.inf))
    @validate_type(int, float)
    def area(self, value:int|float) -> None:
        if isinstance(value, bool) or not math.isfinite(value):
            raise ValueError("area must be a finite number.")
        self.__area = value

    @property
    def efficiency(self) -> int|float:
        return self.__efficiency

    @efficiency.setter
    @validate_range(min=math.nextafter(0,math.inf), max=1)
    @validate_type(int, float)
    def efficiency(self, value:int|float) -> None:
        if isinstance(value, bool) or not math.isfinite(value):
            raise ValueError("efficiency must be a finite number.")
        self.__efficiency = value

    @property
    def azimuth(self) -> int|float:
        return self.__azimuth

    @azimuth.setter
    @validate_range(min=math.nextafter(-360, math.inf), max=math.nextafter(360,-math.inf))
    @validate_type(int, float)
    def azimuth(self, value:int|float) -> None:
        if isinstance(value, bool) or not math.isfinite(value):
            raise ValueError("azimuth must be a finite number.")
        self.__azimuth = value

    @property
    def tilt(self) -> int|float:
        return self.__tilt

    @tilt.setter
    @validate_range(min=0, max=90)
    @validate_type(int, float)
    def tilt(self, value:int|float) -> None:
        if isinstance(value, bool) or not math.isfinite(value):
            raise ValueError("tilt must be a finite number.")
        self.__tilt = value

    """ identity and equality
    """

    @property
    def ID(self) -> str:
        return self.__ID

    def __hash__(self) -> int:
        return hash(self.ID)

    def __eq__(self, other:SolarThermalCollector) -> bool:
        return isinstance(other, SolarThermalCollector) and self.ID == other.ID

    """ in-out
    """

    @staticmethod
    def from_json(
        input:SimpleNamespace
        ) -> SolarThermalCollector:

        return SolarThermalCollector(
            input.name,
            input.area      ,
            input.efficiency,
            input.azimuth   ,
            input.tilt      ,
            ID=input.id
        )

    def to_dragon(self) -> dragon.SolarThermalCollector:

        return dragon.SolarThermalCollector(
            self.ID,
            self.area      ,
            self.tilt      ,
            (360-self.azimuth)%360,
            self.efficiency,
        )

    """ representation
    """

    def __repr__(self) -> str:
        return f"<SolarThermalCollector {self.name} (ID={self.ID}) at {hex(id(self))}>"


class NoneSource(SourceSystem):
    
    # ID for singleton instance
    ID = f"{SpecialTag.SPECIAL}{AUTOID_PREFIX.SOURCE_SYSTEM}-NONE"
    
    # NoneSource is a singleton class
    _instance = None    
    def __new__(cls, *args, **kwargs):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance
    
    # none-source cannot be dragonized
    def to_dragon(self) -> None:
        return None


# ---------------------------------------------------------------------------- #
#                             HEAT STORAGE SYSTEMS                             #
# ---------------------------------------------------------------------------- #

class HeatStorageSystem:
    
    TYPE_MAPPER = {}


class IceStorage(HeatStorageSystem):
    
    def __init__(self,
        name    :str,
        capacity:int|float,
        *,
        ID:str|None=None,
        ) -> None:
        
        # user properties
        self.name = name
        
        # fundamental properties
        self.capacity = capacity
        
        # set default ID if not specified
        if ID is None:
            ID = f"{AUTOID_PREFIX.HEAT_STORAGE}AUTOID{hex(id(self))}"
        self.__ID = ID
        
    """ fundamental properties
    """
    
    @property
    def capacity(self) -> int|float:
        return self.__capacity
    
    @capacity.setter
    @validate_range(min=math.nextafter(0,math.inf))
    @validate_type(int, float)
    def capacity(self, value:int|float) -> None:

        if isinstance(value, bool):
            raise TypeError(
                "capacity must be a positive finite number in kWh."
            )

        if not math.isfinite(value):
            raise ValueError(
                "capacity must be a positive finite number in kWh."
            )

        self.__capacity = value
        
    """ identity and equality
    """
    
    @property
    def ID(self) -> str:
        return self.__ID
    
    def __hash__(self) -> int:
        return hash(self.ID)
    
    def __eq__(self, other:IceStorage) -> bool:
        
        # type validation
        if not isinstance(other, IceStorage):
            raise TypeError(
                f"Cannot compare {type(self)} instance with {type(other)} instance"
            )
            
        return self.capacity == other.capacity
    
    """ in-out
    """
    
    @staticmethod
    def from_json(
        input:SimpleNamespace,
        ) -> IceStorage:
        
        return IceStorage(
            input.name,
            input.capacity,
            ID=input.id,
        )
    
    def to_dragon(self) -> dragon.IceStorage:
        
        return dragon.IceStorage(
            self.ID,
            self.capacity,
        )

    """ representation
    """
    
    def __str__(self) -> str:
        return (
            f"IceStorage {self.name} (ID={self.ID})\n"
            f"\t- capacity={self.capacity:4,.1f}kWh"
        )
    
    def __repr__(self) -> str:
        return f"<IceStorage {self.name} (ID={self.ID}) at {hex(id(self))}>"
    

class ChilledWaterStorage(HeatStorageSystem):
    
    def __init__(self,
        name  :str,
        volume:int|float,
        *,
        ID:str|None=None,
        ) -> None:
        
        # user properties
        self.name = name
        
        # fundamental properties
        self.volume = volume
        
        # set default ID if not specified
        if ID is None:
            ID = f"{AUTOID_PREFIX.HEAT_STORAGE}AUTOID{hex(id(self))}"
        self.__ID = ID
        
    """ fundamental properties
    """
    
    @property
    def volume(self) -> int|float:
        return self.__volume
    
    @volume.setter
    @validate_range(min=math.nextafter(0,math.inf))
    @validate_type(int, float)
    def volume(self, value:int|float) -> None:

        if isinstance(value, bool):
            raise TypeError(
                "volume must be a positive finite number in m3."
            )

        if not math.isfinite(value):
            raise ValueError(
                "volume must be a positive finite number in m3."
            )

        self.__volume = value
        
    """ identity and equality
    """
    
    @property
    def ID(self) -> str:
        return self.__ID
    
    def __hash__(self) -> int:
        return hash(self.ID)
    
    def __eq__(self, other:ChilledWaterStorage) -> bool:
        
        # type validation
        if not isinstance(other, ChilledWaterStorage):
            raise TypeError(
                f"Cannot compare {type(self)} instance with {type(other)} instance"
            )
            
        return self.volume == other.volume
    
    """ in-out
    """
    
    @staticmethod
    def from_json(
        input:SimpleNamespace,
        ) -> ChilledWaterStorage:
        
        return ChilledWaterStorage(
            input.name,
            input.volume,
            ID=input.id,
        )
    
    def to_dragon(self) -> dragon.ChilledWaterStorage:
        
        return dragon.ChilledWaterStorage(
            self.ID,
            self.volume,
        )
        
    """ representation
    """
    
    def __str__(self) -> str:
        return (
            f"ChilledWaterStorage {self.name} (ID={self.ID})\n"
            f"\t- volume={self.volume:4,.1f}m3"
        )
    
    def __repr__(self) -> str:
        return f"<ChilledWaterStorage {self.name} (ID={self.ID}) at {hex(id(self))}>"


# ---------------------------------------------------------------------------- #
#                                     LOOPS                                    #
# ---------------------------------------------------------------------------- #

class Loop:

    TYPE_MAPPER = {}
    SUPPORTED_SOURCES = ()

    def __init__(self,
        name   :str,
        systems:list[SourceSystem],
        *,
        ID:str|None=None,
        ) -> None:

        # repeated members share the same source specification
        self.name = name
        self.systems = systems

        for system in self.systems:
            if not isinstance(system, self.SUPPORTED_SOURCES):
                raise TypeError(
                    f"Unsupported source system for {type(self).__name__} {self.name}: {type(system).__name__}."
                )

        if ID is None:
            ID = f"{AUTOID_PREFIX.LOOP}AUTOID{hex(id(self))}"
        self.__ID = ID

    @property
    def ID(self) -> str:
        return self.__ID

    """ representation
    """

    def __str__(self) -> str:
        return (
            f"{type(self).__name__} {self.name} (ID={self.ID}) with {len(self.systems)} source systems"
        )

    def __repr__(self) -> str:
        return (
            f"<{type(self).__name__} {self.name} (ID={self.ID}) at {hex(id(self))}>"
        )


class HotWaterLoop(Loop):

    SUPPORTED_SOURCES = (
        Boiler                 ,
        DistrictHeating        ,
        HydronicHeatPump       ,
        AbsorptionChillerHeater,
        SolarThermalCollector  ,
    )

    def __init__(self,
        name     :str,
        systems  :list[SourceSystem],
        pump_type:str,
        *,
        ID:str|None=None,
        ) -> None:

        super().__init__(name, systems, ID=ID)
        self.pump_type = pump_type

    """ fundamental properties
    """

    @property
    def pump_type(self) -> str:
        return self.__pump_type

    @pump_type.setter
    @validate_type(str)
    @validate_enum("variable", "constant")
    def pump_type(self, value:str) -> None:
        self.__pump_type = value

    @property
    def heatable(self) -> bool:
        return True

    @property
    def coolable(self) -> bool:
        return False

    """ in-out
    """

    @staticmethod
    def from_json(
        input             :SimpleNamespace,
        source_system_dict:dict[str, SourceSystem],
        ) -> HotWaterLoop:

        return HotWaterLoop(
            input.name,
            [
                source_system_dict[assignment.id]
                for assignment in input.source_system_assignments
                for _ in range(assignment.count)
            ],
            pump_type=input.pump_type,
            ID=input.id,
        )

    def to_dragon(self,
        source_dict:dict[str, dragon.SourceSystem],
        ) -> dragon.HotWaterSourceGroup:

        return dragon.HotWaterSourceGroup(
            self.ID,
            [
                source_dict[system.ID].heatsource
                if isinstance(system, AbsorptionChillerHeater)
                else source_dict[system.ID]
                for system in self.systems
            ],
            pump_type=self.pump_type,
        )


class SteamLoop(Loop):

    SUPPORTED_SOURCES = (SteamBoiler,)

    @property
    def heatable(self) -> bool:
        return True

    @property
    def coolable(self) -> bool:
        return False

    """ in-out
    """

    @staticmethod
    def from_json(
        input             :SimpleNamespace,
        source_system_dict:dict[str, SourceSystem],
        ) -> SteamLoop:

        return SteamLoop(
            input.name,
            [
                source_system_dict[assignment.id]
                for assignment in input.source_system_assignments
                for _ in range(assignment.count)
            ],
            ID=input.id,
        )

    def to_dragon(self,
        source_dict:dict[str, dragon.SourceSystem],
        ) -> dragon.SteamSourceGroup:

        return dragon.SteamSourceGroup(
            self.ID,
            [source_dict[system.ID] for system in self.systems],
        )


class ChilledWaterLoop(Loop):

    SUPPORTED_SOURCES = (
        Chiller          ,
        AbsorptionChiller,
        DistrictCooling  ,
        HydronicHeatPump ,
    )

    def __init__(self,
        name     :str,
        systems  :list[SourceSystem],
        storages :list[HeatStorageSystem],
        pump_type:str,
        *,
        ID:str|None=None,
        ) -> None:

        super().__init__(name, systems, ID=ID)
        self.pump_type = pump_type
        self.storages = storages

    """ fundamental properties
    """

    @property
    def pump_type(self) -> str:
        return self.__pump_type

    @pump_type.setter
    @validate_type(str)
    @validate_enum("variable", "constant")
    def pump_type(self, value:str) -> None:
        self.__pump_type = value

    @property
    def heatable(self) -> bool:
        return False

    @property
    def coolable(self) -> bool:
        return True

    """ in-out
    """

    @staticmethod
    def from_json(
        input              :SimpleNamespace,
        source_system_dict :dict[str, SourceSystem],
        storage_system_dict:dict[str, HeatStorageSystem],
        ) -> ChilledWaterLoop:

        return ChilledWaterLoop(
            input.name,
            [
                source_system_dict[assignment.id]
                for assignment in input.source_system_assignments
                for _ in range(assignment.count)
            ],
            storages=[
                storage_system_dict[assignment.id]
                for assignment in input.heat_storage_system_assignments
                for _ in range(assignment.count)
            ],
            pump_type=input.pump_type,
            ID=input.id,
        )

    def to_dragon(self,
        source_dict:dict[str, dragon.SourceSystem],
        ) -> dragon.ChilledWaterSourceGroup:

        return dragon.ChilledWaterSourceGroup(
            self.ID,
            [source_dict[system.ID] for system in self.systems],
            [storage.to_dragon() for storage in self.storages],
            pump_type=self.pump_type,
        )


class RefrigerantLoop(Loop):

    SUPPORTED_SOURCES = (DXHeatPump,)

    @property
    def heatable(self) -> bool:
        return any(system.heating_capacity != 0 for system in self.systems)

    @property
    def coolable(self) -> bool:
        return any(system.cooling_capacity != 0 for system in self.systems)

    """ in-out
    """

    @staticmethod
    def from_json(
        input             :SimpleNamespace,
        source_system_dict:dict[str, SourceSystem],
        ) -> RefrigerantLoop:

        return RefrigerantLoop(
            input.name,
            [
                source_system_dict[assignment.id]
                for assignment in input.source_system_assignments
                for _ in range(assignment.count)
            ],
            ID=input.id,
        )

    def to_dragon(self,
        source_dict:dict[str, dragon.SourceSystem],
        ) -> dragon.RefrigerantSourceGroup:

        return dragon.RefrigerantSourceGroup(
            self.ID,
            [source_dict[system.ID] for system in self.systems],
        )


# ---------------------------------------------------------------------------- #
#                                 SUPPLY SYSTEM                                #
# ---------------------------------------------------------------------------- #

class SupplySystem:

    # map json input to corresponding subclasses
    # type_mapper class-variable will be defined at the end of the document
    TYPE_MAPPER = {}

    @property
    def heatable(self) -> bool:
        return self.source.heatable

    @property
    def coolable(self) -> bool:
        return self.source.coolable
        
    
class DXIndoorUnit(SupplySystem):
    
    def __init__(self,
        name,
        source:RefrigerantLoop,
        *,
        ID:str|None=None
        ) -> None:

        # user properties
        self.name = name
        
        # fundamental properties
        self.source = source
        
        # set default ID if not specified
        if ID is None:
            ID = f"{AUTOID_PREFIX.SUPPLY_SYSTEM}AUTOID{hex(id(self))}"
        self.__ID = ID
    
    """ fundamental properties
    """
    
    @property
    def source(self) -> RefrigerantLoop:
        return self.__source

    @source.setter
    @validate_type(RefrigerantLoop)
    def source(self, value:RefrigerantLoop) -> None:
        self.__source = value
            
    """ identity and equality
    """
    
    @property
    def ID(self) -> str:
        return self.__ID
    
    def __hash__(self) -> int:
        return hash(self.ID)
    
    def __eq__(self, other:DXIndoorUnit) -> bool:
        
        # type validation
        if not isinstance(other, type(self)):
            raise TypeError(
                f"Cannot compare {type(self)} instance with {type(other)} instance"
            )
            
        # two air handling units are equal if source systems are identical (note: not equal)
        return (self.source is other.source)
    
    """ in-out
    """
            
    @staticmethod
    def from_json(
        input    :SimpleNamespace,
        loop_dict:dict[str, Loop],
        ) -> DXIndoorUnit:

        return DXIndoorUnit(
            input.name,
            loop_dict[input.loop_id],
            ID=input.id,
        )
    
    def to_dragon(self, loop_dict:dict[str, dragon.SourceGroup]) -> dragon.DXIndoorUnit:

        return dragon.DXIndoorUnit(
            self.ID,
            loop_dict[self.source.ID],
        )
        
    """ representation
    """
    
    def __str__(self) -> str:
        return f"DXIndoorUnit {self.name} (ID={self.ID}) using {type(self.source).__name__} {self.source.name}"
    
    def __repr__(self) -> str:
        return f"<DXIndoorUnit {self.name} (ID={self.ID}) at {hex(id(self))}>"


class FanCoilUnit(SupplySystem):
    
    def __init__(self,
        name,
        source:HotWaterLoop|ChilledWaterLoop,
        *,
        ID:str|None=None
        ) -> None:

        # user properties
        self.name = name
        
        # fundamental properties
        self.source = source
        
        # set default ID if not specified
        if ID is None:
            ID = f"{AUTOID_PREFIX.SUPPLY_SYSTEM}AUTOID{hex(id(self))}"
        self.__ID = ID
    
    """ fundamental properties
    """
    
    @property
    def source(self) -> HotWaterLoop|ChilledWaterLoop:
        return self.__source

    @source.setter
    @validate_type(HotWaterLoop, ChilledWaterLoop)
    def source(self, value:HotWaterLoop|ChilledWaterLoop) -> None:
        self.__source = value
            
    """ identity and equality
    """
    
    @property
    def ID(self) -> str:
        return self.__ID
    
    def __hash__(self) -> int:
        return hash(self.ID)
    
    def __eq__(self, other:FanCoilUnit) -> bool:
        
        # type validation
        if not isinstance(other, type(self)):
            raise TypeError(
                f"Cannot compare {type(self)} instance with {type(other)} instance"
            )
            
        # two fan coil units are equal if source systems are identical (note: not equal)
        return (self.source is other.source)
    
    """ in-out
    """
            
    @staticmethod
    def from_json(
        input    :SimpleNamespace,
        loop_dict:dict[str, Loop],
        ) -> FanCoilUnit:

        return FanCoilUnit(
            input.name,
            loop_dict[input.loop_id],
            ID=input.id,
        )
    
    def to_dragon(self, loop_dict:dict[str, dragon.SourceGroup]) -> dragon.FanCoilUnit:
        
        return dragon.FanCoilUnit(
            self.ID,
            loop_dict[self.source.ID],
        )
        
    """ representation
    """
    
    def __str__(self) -> str:
        return f"FanCoilUnit {self.name} (ID={self.ID}) using {type(self.source).__name__} {self.source.name}"
    
    def __repr__(self) -> str:
        return f"<FanCoilUnit {self.name} (ID={self.ID}) at {hex(id(self))}>"
    
class AirHandlingUnit(SupplySystem):

    def __init__(self,
        name:str,
        source:HotWaterLoop|ChilledWaterLoop|RefrigerantLoop,
        airflow_type:str,
        heating_efficiency:int|float,
        cooling_efficiency:int|float,
        *,
        ID:str|None=None,
        ) -> None:

        # user properties
        self.name = name

        # fundamental properties
        self.source = source
        self.airflow_type = airflow_type
        self.heating_efficiency = heating_efficiency
        self.cooling_efficiency = cooling_efficiency

        # set default ID if not specified
        if ID is None:
            ID = f"{AUTOID_PREFIX.SUPPLY_SYSTEM}AUTOID{hex(id(self))}"
        self.__ID = ID

    """ fundamental properties
    """

    @property
    def source(self) -> HotWaterLoop|ChilledWaterLoop|RefrigerantLoop:
        return self.__source

    @source.setter
    @validate_type(HotWaterLoop, ChilledWaterLoop, RefrigerantLoop)
    def source(self, value:HotWaterLoop|ChilledWaterLoop|RefrigerantLoop) -> None:
        self.__source = value

    @property
    def airflow_type(self) -> str:
        return self.__airflow_type

    @airflow_type.setter
    @validate_type(str)
    @validate_enum("constant", "variable")
    def airflow_type(self, value:str) -> None:
        self.__airflow_type = value

    @property
    def heating_efficiency(self) -> int|float:
        return self.__heating_efficiency

    @heating_efficiency.setter
    @validate_type(int, float)
    @validate_range(min=0, max=1)
    def heating_efficiency(self, value:int|float) -> None:

        if isinstance(value, bool):
            raise TypeError("heating_efficiency must be a number, not bool.")

        if not math.isfinite(value):
            raise ValueError("heating_efficiency must be finite.")

        self.__heating_efficiency = value

    @property
    def cooling_efficiency(self) -> int|float:
        return self.__cooling_efficiency

    @cooling_efficiency.setter
    @validate_type(int, float)
    @validate_range(min=0, max=1)
    def cooling_efficiency(self, value:int|float) -> None:

        if isinstance(value, bool):
            raise TypeError("cooling_efficiency must be a number, not bool.")

        if not math.isfinite(value):
            raise ValueError("cooling_efficiency must be finite.")

        self.__cooling_efficiency = value

    """ identity and equality
    """

    @property
    def ID(self) -> str:
        return self.__ID

    def __hash__(self) -> int:
        return hash(self.ID)

    def __eq__(self, other:AirHandlingUnit) -> bool:

        # type validation
        if not isinstance(other, type(self)):
            raise TypeError(
                f"Cannot compare {type(self)} instance with {type(other)} instance"
            )

        # equal operating properties and identical source systems
        return (self.source             is other.source            ) and\
               (self.airflow_type       == other.airflow_type      ) and\
               (self.heating_efficiency == other.heating_efficiency) and\
               (self.cooling_efficiency == other.cooling_efficiency)

    """ in-out
    """

    @staticmethod
    def from_json(
        input    :SimpleNamespace,
        loop_dict:dict[str, Loop],
        ) -> AirHandlingUnit:

        required_fields = ("fan_type", "heat_recovery")
        missing_fields = [field for field in required_fields if not hasattr(input, field)]
        if missing_fields:
            raise ValueError(
                f"AirHandlingUnit {input.id!r} requires {', '.join(missing_fields)}."
            )

        if hasattr(input, "airflow_type"):
            raise ValueError(
                f"AirHandlingUnit {input.id!r}: use fan_type in GRM; "
                "airflow_type is the Python API property."
            )

        if not isinstance(input.heat_recovery, bool):
            raise TypeError(
                f"AirHandlingUnit {input.id!r}: heat_recovery must be bool."
            )

        efficiency_fields = ("efficiency_heating", "efficiency_cooling")
        if input.heat_recovery:
            missing_fields = [field for field in efficiency_fields if not hasattr(input, field)]
            if missing_fields:
                raise ValueError(
                    f"AirHandlingUnit {input.id!r} requires "
                    f"{', '.join(missing_fields)} when heat_recovery is true."
                )
            heating_efficiency = input.efficiency_heating
            cooling_efficiency = input.efficiency_cooling

        else:
            supplied_fields = [field for field in efficiency_fields if hasattr(input, field)]
            if supplied_fields:
                raise ValueError(
                    f"AirHandlingUnit {input.id!r}: "
                    f"{', '.join(supplied_fields)} must be omitted "
                    "when heat_recovery is false."
                )
            heating_efficiency = 0
            cooling_efficiency = 0

        return AirHandlingUnit(
            input.name,
            loop_dict[input.loop_id],
            input.fan_type,
            heating_efficiency=heating_efficiency,
            cooling_efficiency=cooling_efficiency,
            ID=input.id,
        )

    def to_dragon(self,
        loop_dict:dict[str, dragon.SourceGroup],
        ) -> dragon.HydronicAirHandlingUnit|dragon.RefrigerantAirHandlingUnit:

        if isinstance(self.source, RefrigerantLoop):
            dragon_type = dragon.RefrigerantAirHandlingUnit
        else:
            dragon_type = dragon.HydronicAirHandlingUnit

        return dragon_type(
            name=self.ID,
            source=loop_dict[self.source.ID],
            airflow_type=self.airflow_type,
            heating_efficiency=self.heating_efficiency,
            cooling_efficiency=self.cooling_efficiency,
        )

    """ representation
    """

    def __str__(self) -> str:
        return (
            f"AirHandlingUnit {self.name} (ID={self.ID}) "
            f"with {self.airflow_type} airflow using "
            f"{type(self.source).__name__} {self.source.name}"
        )

    def __repr__(self) -> str:
        return (
            f"<AirHandlingUnit {self.name} "
            f"(ID={self.ID}) at {hex(id(self))}>"
        )

class Radiator(SupplySystem):
    
    def __init__(self,
        name:str,
        source:HotWaterLoop|SteamLoop,
        capacity:int|float|None=None,
        *,
        ID:str|None=None
        ) -> None:
        
        # user property
        self.name = name
        
        # fundamental properties
        self.capacity = None if capacity is None else capacity
        self.source   = source
        
        # set default ID if not specified
        if ID is None:
            ID = f"{AUTOID_PREFIX.SUPPLY_SYSTEM}AUTOID{hex(id(self))}"
        self.__ID = ID
        
    """ fundamental properties
    """
    
    @property
    def capacity(self) -> int|float:
        return self.__capacity
    
    @capacity.setter
    @validate_range(min=math.nextafter(0,math.inf))
    @validate_type(int, float, allow_none=True)
    def capacity(self, value: int|float) -> None:
        self.__capacity = value
    
    @property
    def source(self) -> HotWaterLoop|SteamLoop:
        return self.__source

    @source.setter
    @validate_type(HotWaterLoop, SteamLoop)
    def source(self, value:HotWaterLoop|SteamLoop) -> None:
        self.__source = value
    
    """ identity and equality
    """
    
    @property
    def ID(self) -> str:
        return self.__ID
    
    def __hash__(self) -> int:
        return hash(self.ID)
    
    def __eq__(self, other:Radiator) -> bool:
        
        # type validation
        if not isinstance(other, Radiator):
            raise TypeError(
                f"Cannot compare {type(self)} instance with {type(other)} instance"
            )
            
        # two air handling units are equal if capacities are equal and source systems are identical (note: not equal)
        return (self.capacity == other.capacity) and\
               (self.source   is other.source  )
    
    """ in-out
    """
    
    @staticmethod
    def from_json(
        input    :SimpleNamespace,
        loop_dict:dict[str, Loop],
        ) -> Radiator:

        return Radiator(
            input.name,
            loop_dict[input.loop_id],
            getattr(input, "capacity_heating", None),
            ID=input.id,
        )

    def to_dragon(self, loop_dict:dict[str, dragon.SourceGroup]) -> dragon.Radiator:

        return dragon.Radiator(
            self.ID,
            self.capacity,
            loop_dict[self.source.ID],
        )
        
    """ representation
    """
    
    def __str__(self) -> str:
        return f"Radiator {self.name} (ID={self.ID}) using {type(self.source).__name__} {self.source.name}"
    
    def __repr__(self) -> str:
        return f"<Radiator {self.name} (ID={self.ID}) at {hex(id(self))}>"
    
    
class ElectricRadiator(SupplySystem):
    
    def __init__(self,
        name:str,
        capacity:int|float|None=None,
        *,
        ID:str|None=None
        ) -> None:
        
        # user property
        self.name = name
        
        # fundamental properties
        self.capacity = None if capacity is None else capacity
        
        # an electric radiator doesn't require source system
        self.__source = NoneSource()
        
        # set default ID if not specified
        if ID is None:
            ID = f"{AUTOID_PREFIX.SUPPLY_SYSTEM}AUTOID{hex(id(self))}"
        self.__ID = ID
        
    """ fundamental properties
    """
    
    @property
    def capacity(self) -> int|float|None:
        return self.__capacity
    
    @capacity.setter
    @validate_range(min=math.nextafter(0,math.inf))
    @validate_type(int, float, allow_none=True)
    def capacity(self, value: int|float|None) -> None:
        self.__capacity = value
        
    @property
    def source(self) -> NoneSource:
        return self.__source

    @property
    def heatable(self) -> bool:
        return True

    @property
    def coolable(self) -> bool:
        return False
    
    """ identity and equality
    """
    
    @property
    def ID(self) -> str:
        return self.__ID
    
    def __hash__(self) -> int:
        return hash(self.ID)
    
    def __eq__(self, other:ElectricRadiator) -> bool:
        
        # type validation
        if not isinstance(other, ElectricRadiator):
            raise TypeError(
                f"Cannot compare {type(self)} instance with {type(other)} instance"
            )
            
        # two air handling units are equal if capacities are equal 
        return (self.capacity == other.capacity)
    
    """ in-out
    """
    
    @staticmethod
    def from_json(
        input    :SimpleNamespace,
        loop_dict:dict[str, Loop],
        ) -> ElectricRadiator:

        return ElectricRadiator(
            input.name,
            getattr(input, "capacity_heating", None),
            ID=input.id,
        )

    def to_dragon(self, loop_dict:dict[str, dragon.SourceGroup]) -> dragon.ElectricRadiator:

        return dragon.ElectricRadiator(
            self.ID,
            self.capacity,
        )
    
    """ representation
    """
    
    def __str__(self) -> str:
        
        # formatting capacity
        cap_str = f"{self.capacity*Unit.W_TO_KW:4,.1f}kW" if self.capacity is not None else "autosize"
        
        return f"Electric radiator {self.name} with capacity={cap_str} (ID={self.ID})"
    
    def __repr__(self) -> str:
        return f"<ElectricRadiator {self.name} (ID={self.ID}) at {hex(id(self))}>"
        
        
class RadiantFloor(SupplySystem):
    
    def __init__(self,
        name,
        source:HotWaterLoop,
        *,
        ID:str|None=None
        ) -> None:

        # user properties
        self.name = name
        
        # fundamental properties
        self.source = source
        
        # set default ID if not specified
        if ID is None:
            ID = f"{AUTOID_PREFIX.SUPPLY_SYSTEM}AUTOID{hex(id(self))}"
        self.__ID = ID
    
    """ fundamental properties
    """
    
    @property
    def source(self) -> HotWaterLoop:
        return self.__source

    @source.setter
    @validate_type(HotWaterLoop)
    def source(self, value:HotWaterLoop) -> None:
        self.__source = value
        
    @property
    def heatable(self) -> bool:
        return True
    
    @property
    def coolable(self) -> bool:
        return False
    
    """ identity and equality
    """
    
    @property
    def ID(self) -> str:
        return self.__ID
    
    def __hash__(self) -> int:
        return hash(self.ID)
    
    def __eq__(self, other:RadiantFloor) -> bool:
        
        # type validation
        if not isinstance(other, RadiantFloor):
            raise TypeError(
                f"Cannot compare {type(self)} instance with {type(other)} instance"
            )
            
        # two radiant floors are equal if source systems are identical (note: not equal)
        return (self.source is other.source)
    
    """ in-out
    """
    
    @staticmethod
    def from_json(
        input    :SimpleNamespace,
        loop_dict:dict[str, Loop],
        ) -> RadiantFloor:

        return RadiantFloor(
            input.name,
            loop_dict[input.loop_id],
            ID=input.id,
        )

    def to_dragon(self, loop_dict:dict[str, dragon.SourceGroup]) -> dragon.RadiantFloor:

        return dragon.RadiantFloor(
            self.ID,
            loop_dict[self.source.ID],
        )
        
    """ representation
    """
    
    def __str__(self) -> str:
        return f"Radiant floor {self.name} (ID={self.ID}) using {type(self.source).__name__} {self.source.name}"
    
    def __repr__(self) -> str:
        return f"<RadiantFloor {self.name} (ID={self.ID}) at {hex(id(self))}>"
            

class ElectricRadiantFloor(SupplySystem):
    
    def __init__(self,
        name:str,
        *,
        ID:str|None=None
        ) -> None:
        
        # user property
        self.name = name
        
        # an electric radiant floor doesn't require source system
        self.__source = NoneSource()
        
        # set default ID if not specified
        if ID is None:
            ID = f"{AUTOID_PREFIX.SUPPLY_SYSTEM}AUTOID{hex(id(self))}"
        self.__ID = ID
        
    """ fundamental properties
    """
    
    @property
    def source(self) -> NoneSource:
        return self.__source
    
    @property
    def heatable(self) -> bool:
        return True

    @property
    def coolable(self) -> bool:
        return False
    
    """ identity and equality
    """
    
    @property
    def ID(self) -> str:
        return self.__ID
    
    def __hash__(self) -> int:
        return hash(self.ID)
    
    def __eq__(self, other:ElectricRadiantFloor) -> bool:
        
        # type validation
        if not isinstance(other, ElectricRadiantFloor):
            raise TypeError(
                f"Cannot compare {type(self)} instance with {type(other)} instance"
            )
            
        # two electric radiant floors are always equal (no fundamental properties)
        return True
    
    """ in-out
    """
    
    @staticmethod
    def from_json(
        input    :SimpleNamespace,
        loop_dict:dict[str, Loop],
        ) -> ElectricRadiantFloor:

        return ElectricRadiantFloor(
            input.name,
            ID=input.id,
        )

    def to_dragon(self, loop_dict:dict[str, dragon.SourceGroup]) -> dragon.ElectricRadiantFloor:

        return dragon.ElectricRadiantFloor(
            self.ID,
        )
    
    """ representation
    """
    
    def __str__(self) -> str:
        
        return f"Electric radiant floor {self.name} (ID={self.ID})"
    
    def __repr__(self) -> str:
        return f"<ElectricRadiantFloor {self.name} (ID={self.ID}) at {hex(id(self))}>"

# ---------------------------------------------------------------------------- #
#                                 OTHER SYSTEMS                                #
# ---------------------------------------------------------------------------- #

class VentilationSystem:
    
    def __init__(self,
        name:str,
        airflow_rate      :int|float|None=None,
        heating_efficiency:int|float|None=None,
        cooling_efficiency:int|float|None=None,
        *,
        ID:str|None=None
        ) -> None:
        
        # user property
        self.name = name
        
        # fundamental properties
        self.airflow_rate = airflow_rate
        self.heating_efficiency = 0.7  if heating_efficiency is None else heating_efficiency
        self.cooling_efficiency = 0.45 if cooling_efficiency is None else cooling_efficiency
        
        # set default ID if not specified
        if ID is None:
            ID = f"{AUTOID_PREFIX.HEAT_EXCHANGER}AUTOID{hex(id(self))}"
        self.__ID = ID
    
    """ fundamental properties
    """
    
    @property
    def airflow_rate(self) -> int|float|None:
        return self.__airflow_rate
    
    @airflow_rate.setter
    @validate_range(min=math.nextafter(0,math.inf))
    @validate_type(int, float,allow_none=True)
    def airflow_rate(self, value:int|float|None) -> None:
        self.__airflow_rate = value
    
    @property
    def heating_efficiency(self) -> int|float:
        return self.__heating_efficiency
    
    @heating_efficiency.setter
    @validate_range(min=math.nextafter(0,math.inf), max=math.nextafter(1,-math.inf))
    @validate_type(int, float)
    def heating_efficiency(self, value:int|float) -> None:
        self.__heating_efficiency = value
        
    @property
    def cooling_efficiency(self) -> int|float:
        return self.__cooling_efficiency
    
    @cooling_efficiency.setter
    @validate_range(min=math.nextafter(0,math.inf), max=math.nextafter(1,-math.inf))
    @validate_type(int, float)
    def cooling_efficiency(self, value:int|float) -> None:
        self.__cooling_efficiency = value
        
    """ identity and equality
    """
    
    @property
    def ID(self) -> str:
        return self.__ID
    
    def __hash__(self) -> int:
        return hash(self.ID)
    
    def __eq__(self, other:VentilationSystem) -> bool:
        
        # type validation
        if not isinstance(other, VentilationSystem):
            raise TypeError(
                f"Cannot compare {type(self)} instance with {type(other)} instance"
            )    
            
        # two ventilation systems are equal if all efficiencies are equal
        return (self.airflow_rate == other.airflow_rate) and\
               (self.heating_efficiency == other.heating_efficiency) and\
               (self.cooling_efficiency == other.cooling_efficiency)
               
    
    """ in-out
    """
    
    @staticmethod
    def from_json(
        input:SimpleNamespace
        ) -> VentilationSystem:
        
        return VentilationSystem(
            input.name,
            getattr(input, "airflow_rate", None),
            getattr(input, "efficiency_heating", None),
            getattr(input, "efficiency_cooling", None),
            ID=input.id,
        )
    
    def to_dragon(self) -> dragon.EnergyRecoveryVentilator:
        
        return dragon.EnergyRecoveryVentilator(
            self.ID,
            self.heating_efficiency,
            self.cooling_efficiency,
            airflow_rate=self.airflow_rate,
        )
    
    """ representation
    """
    
    def __str__(self) -> str:
        
        airflow_str = f"{self.airflow_rate*Unit.M3_PER_S_TO_CMH:.1f} CMH" if self.airflow_rate is not None else "unspecified"
        
        return f"Ventilator (HEX) {self.name} (ID={self.ID}) with flow rate = {airflow_str}, eff_h={self.heating_efficiency*Unit.FRACTION_TO_PERCENT:.1f}%, eff_c={self.cooling_efficiency*Unit.FRACTION_TO_PERCENT:.1f}%"
    
    def __repr__(self) -> str:
        return f"<VentilationSystem {self.name} (ID={self.ID}) at {hex(id(self))}>"
    

class GeneratorSystem:

    TYPE_MAPPER = {}


class PhotoVoltaicSystem(GeneratorSystem):
    
    def __init__(self,
        name:str,
        area      :int|float,
        efficiency:int|float,
        azimuth   :int|float, # clockwise from north
        tilt      :int|float,
        *,
        ID:str|None=None
        ) -> None:
        
        # user properties
        self.name = name
        
        # fundamental properties
        self.area      =area
        self.efficiency=efficiency
        self.azimuth   =azimuth
        self.tilt      =tilt

        # set default ID if not specified
        if ID is None:
            ID = f"{AUTOID_PREFIX.PV_PANEL}AUTOID{hex(id(self))}"
        self.__ID = ID

    """ fundamental properties
    """
    
    @property
    def area(self) -> int|float:
        return self.__area
    
    @area.setter
    @validate_range(min=math.nextafter(0,math.inf))
    @validate_type(int, float)
    def area(self, value:int|float) -> None:
        self.__area = value
        
    @property
    def efficiency(self) -> int|float:
        return self.__efficiency
    
    @efficiency.setter
    @validate_range(min=math.nextafter(0,math.inf), max=1)
    @validate_type(int, float)
    def efficiency(self, value:int|float) -> None:
        self.__efficiency = value
        
    @property
    def azimuth(self) -> int|float:
        return self.__azimuth
    
    @azimuth.setter
    @validate_range(min=math.nextafter(-360, math.inf), max=math.nextafter(360,-math.inf))
    @validate_type(int, float)
    def azimuth(self, value:int|float) -> None:
        self.__azimuth = value
        
    @property
    def tilt(self) -> int|float:
        return self.__tilt
    
    @tilt.setter
    @validate_range(min=0, max=90)
    @validate_type(int, float)
    def tilt(self, value:int|float) -> None:
        self.__tilt = value

    """ identity and equality
    """
    
    @property
    def ID(self) -> str:
        return self.__ID
    
    def __hash__(self) -> int:
        return hash(self.ID)
    
    def __eq__(self, other:PhotoVoltaicSystem) -> bool:
        
        # type validation
        if not isinstance(other, PhotoVoltaicSystem):
            raise TypeError(
                f"Cannot compare {type(self)} instance with {type(other)} instance"
            )
            
        # two PV-panels are equal if physical properties and specifications are equal
        return (self.area       == other.area      ) and\
               (self.efficiency == other.efficiency) and\
               (self.azimuth    == other.azimuth   ) and\
               (self.tilt       == other.tilt      )
    
    """ in-out
    """
    
    @staticmethod
    def from_json(
        input:SimpleNamespace
        ) -> PhotoVoltaicSystem:
        
        return PhotoVoltaicSystem(
            input.name,
            input.area      ,
            input.efficiency,
            input.azimuth   ,
            input.tilt      ,
            ID=input.id
        )
    
    def to_dragon(self):
        
        return dragon.PhotoVoltaicPanel(
            self.ID,
            self.area      ,
            self.tilt      ,
            (360-self.azimuth)%360,
            self.efficiency,
        )
        
    """ representation
    """
    
    def __str__(self) -> str:
        return f"{self.area:.1f}m2 PV panel {self.name}: eff={self.efficiency*Unit.FRACTION_TO_PERCENT:.1f}%, azim={self.azimuth:.1f}°, tilt={self.tilt:.1f}°"
    
    def __repr__(self) -> str:
        return f"<PhotoVoltaicSystem {self.name} (ID={self.ID}) at {hex(id(self))}>"
    

class WindTurbineSystem(GeneratorSystem):
    """Wind turbine product with net rated electrical capacity in W."""

    def __init__(
        self,
        name: str,
        capacity: int | float,
        type: str,
        *,
        ID: str | None = None,
    ) -> None:

        self.name = name
        self.capacity = capacity
        self.type = type

        if ID is None:
            ID = f"{AUTOID_PREFIX.WIND_TURBINE}AUTOID{hex(id(self))}"

        self.__ID = ID

    @property
    def capacity(self) -> int | float:
        return self.__capacity

    @capacity.setter
    @validate_type(int, float)
    def capacity(self, value: int | float) -> None:

        if isinstance(value, bool):
            raise TypeError("capacity must be a number, not bool.")

        if not math.isfinite(value) or value <= 0:
            raise ValueError(
                "capacity must be finite and greater than zero."
            )

        self.__capacity = value

    @property
    def type(self) -> str:
        return self.__type

    @type.setter
    @validate_type(str)
    @validate_enum("horizontal", "vertical")
    def type(self, value: str) -> None:
        self.__type = value

    @property
    def ID(self) -> str:
        return self.__ID

    @staticmethod
    def from_json(input: SimpleNamespace) -> WindTurbineSystem:

        return WindTurbineSystem(
            input.name,
            input.capacity,
            input.type,
            ID=input.id,
        )

    def to_dragon(self) -> dragon.WindTurbine:

        return dragon.WindTurbine(
            name=self.ID,
            capacity=self.capacity,
            type=self.type,
        )

    def __str__(self) -> str:

        return (
            f"{self.capacity:.1f}W {self.type} wind turbine "
            f"{self.name} (ID={self.ID})"
        )

    def __repr__(self) -> str:

        return (
            f"<WindTurbineSystem {self.name} "
            f"(ID={self.ID}) at {hex(id(self))}>"
        )
        

class FuelCellSystem(GeneratorSystem):
    
    def __init__(self,
        name:str,
        capacity                :int|float,
        electric_efficiency     :int|float,
        heat_recovery_efficiency:int|float,
        *,
        ID:str|None=None
        ) -> None:
        
        # user properties
        self.name = name
        
        # fundamental properties
        self.capacity                 = capacity
        self.electric_efficiency      = electric_efficiency
        self.heat_recovery_efficiency = heat_recovery_efficiency

        # set default ID if not specified
        if ID is None:
            ID = f"{AUTOID_PREFIX.FUEL_CELL}AUTOID{hex(id(self))}"
        self.__ID = ID

    """ fundamental properties
    """
    
    @property
    def capacity(self) -> int|float:
        return self.__capacity
    
    @capacity.setter
    @validate_range(min=math.nextafter(0,math.inf))
    @validate_type(int, float)
    def capacity(self, value:int|float) -> None:
        self.__capacity = value
        
    @property
    def electric_efficiency(self) -> int|float:
        return self.__electric_efficiency
    
    @electric_efficiency.setter
    @validate_range(min=math.nextafter(0,math.inf), max=1)
    @validate_type(int, float)
    def electric_efficiency(self, value:int|float) -> None:
        self.__electric_efficiency = value
        
    @property
    def heat_recovery_efficiency(self) -> int|float:
        return self.__heat_recovery_efficiency
    
    @heat_recovery_efficiency.setter
    @validate_range(min=0, max=1)
    @validate_type(int, float)
    def heat_recovery_efficiency(self, value:int|float) -> None:
        self.__heat_recovery_efficiency = value

    """ identity and equality
    """
    
    @property
    def ID(self) -> str:
        return self.__ID
    
    def __hash__(self) -> int:
        return hash(self.ID)
    
    def __eq__(self, other:FuelCellSystem) -> bool:
        
        # type validation
        if not isinstance(other, FuelCellSystem):
            raise TypeError(
                f"Cannot compare {type(self)} instance with {type(other)} instance"
            )
            
        # two fuel cells are equal if all fundamental properties are equal
        return (self.capacity                 == other.capacity                ) and\
               (self.electric_efficiency      == other.electric_efficiency     ) and\
               (self.heat_recovery_efficiency == other.heat_recovery_efficiency)
    
    """ in-out
    """
    
    @staticmethod
    def from_json(
        input:SimpleNamespace
        ) -> FuelCellSystem:
        
        return FuelCellSystem(
            input.name,
            input.capacity,
            input.electric_efficiency,
            input.heat_recovery_efficiency,
            ID=input.id
        )
    
    def to_dragon(self) -> dragon.FuelCell:
        
        return dragon.FuelCell(
            self.ID,
            self.capacity,
            self.electric_efficiency,
            self.heat_recovery_efficiency,
        )
        
    """ representation
    """
    
    def __str__(self) -> str:
        return f"{self.capacity:.1f}W fuel cell {self.name}: electric_eff={self.electric_efficiency*Unit.FRACTION_TO_PERCENT:.1f}%, heat_eff={self.heat_recovery_efficiency*Unit.FRACTION_TO_PERCENT:.1f}%"
    
    def __repr__(self) -> str:
        return f"<FuelCellSystem {self.name} (ID={self.ID}) at {hex(id(self))}>"


class ElectricStorageSystem(GeneratorSystem):
    """Electrical storage product with energy in Wh and rated power in W."""

    def __init__(self,
        name:str,
        energy_capacity:int|float,
        rated_power:int|float|None=None,
        *,
        ID:str|None=None,
        ) -> None:

        self.name = name
        self.energy_capacity = energy_capacity
        self.rated_power = rated_power

        if ID is None:
            ID = f"{AUTOID_PREFIX.ELECTRIC_STORAGE}AUTOID{hex(id(self))}"
        self.__ID = ID

    @property
    def energy_capacity(self) -> int|float:
        return self.__energy_capacity

    @energy_capacity.setter
    @validate_range(min=math.nextafter(0, math.inf))
    @validate_type(int, float)
    def energy_capacity(self, value:int|float) -> None:
        self.__energy_capacity = value

    @property
    def rated_power(self) -> int|float:

        if self.__rated_power is None:
            return dragon.ElectricStorage.default_rated_power(
                self.energy_capacity
            )

        return self.__rated_power

    @rated_power.setter
    @validate_range(min=math.nextafter(0, math.inf))
    @validate_type(int, float, allow_none=True)
    def rated_power(self, value:int|float|None) -> None:
        self.__rated_power = value

    @property
    def ID(self) -> str:
        return self.__ID

    @staticmethod
    def from_json(
        input:SimpleNamespace,
        ) -> ElectricStorageSystem:

        return ElectricStorageSystem(
            input.name,
            input.energy_capacity,
            input.rated_power,
            ID=input.id,
        )

    def to_dragon(self) -> dragon.ElectricStorage:

        return dragon.ElectricStorage(
            self.ID,
            self.energy_capacity,
            self.rated_power,
        )

    def __str__(self) -> str:
        return (
            f"{self.energy_capacity:.1f}Wh {self.rated_power:.1f}W "
            f"ESS {self.name} (ID={self.ID})"
        )

    def __repr__(self) -> str:
        return (
            f"<ElectricStorageSystem {self.name} "
            f"(ID={self.ID}) at {hex(id(self))}>"
        )
    
# ---------------------------------------------------------------------------- #
#                                 CHILD CLASSES                                #
# ---------------------------------------------------------------------------- #

SupplySystem.TYPE_MAPPER = {
    "dx_indoor_unit"          : DXIndoorUnit        ,
    "fan_coil_unit"           : FanCoilUnit         ,
    "air_handling_unit"       : AirHandlingUnit     ,
    "radiator"                : Radiator            ,
    "electric_radiator"       : ElectricRadiator    ,
    "radiant_floor"           : RadiantFloor        ,
    "electric_radiant_floor"  : ElectricRadiantFloor,
}

Loop.TYPE_MAPPER = {
    "hot_water"    : HotWaterLoop,
    "steam"        : SteamLoop,
    "chilled_water": ChilledWaterLoop,
    "refrigerant"  : RefrigerantLoop,
}

SourceSystem.TYPE_MAPPER = {
    "dx_heatpump"              : DXHeatPump             ,
    "air_source_heatpump"      : AirSourceHeatPump      ,
    "water_source_heatpump"    : WaterSourceHeatPump    ,
    "ground_source_heatpump"   : GroundSourceHeatPump   ,
    "chiller"                  : Chiller                ,
    "absorption_chiller"       : AbsorptionChiller      ,
    "absorption_chiller_heater": AbsorptionChillerHeater,
    "solar_thermal_collector"  : SolarThermalCollector  ,
    "district_cooling"         : DistrictCooling        ,
    "boiler"                   : Boiler                 ,
    "steam_boiler"             : SteamBoiler            ,
    "district_heating"         : DistrictHeating        ,
}

HeatStorageSystem.TYPE_MAPPER = {
    "ice"          : IceStorage        ,
    "chilled_water": ChilledWaterStorage,
}

GeneratorSystem.TYPE_MAPPER = {
    "photovoltaic_panel"     : PhotoVoltaicSystem   ,
    "wind_turbine"           : WindTurbineSystem    ,
    "fuel_cell"              : FuelCellSystem       ,
    "electric_storage_system": ElectricStorageSystem,
}



