
# ------------------------------------------------------------------------ #
#                                  MODULES                                 #
# ------------------------------------------------------------------------ #

# built-in modules
from __future__ import annotations
import math
from bisect import bisect_right
from abc    import (
    ABC           ,
    abstractmethod,
)
from copy    import copy
from enum    import Enum
import warnings
import calendar
import hashlib
import re
from datetime import date, timedelta
from copy import copy, deepcopy
from dataclasses import dataclass
from calendar import monthrange
from collections import Counter, defaultdict
from typing  import (
    final        ,
    TYPE_CHECKING,
)

# third-party modules

# local modules
from ..imugi import (
    IdfObject,
    IDF      ,
)
from ..utils import (
    validate_type ,
    validate_range,
    validate_enum ,
)
from ..constants import (
    Unit   ,
    THERMAL,
)
from .profile import (
    Schedule    ,
    ScheduleType,
)
from .construction import (
    Material,
    Layer,
)
from ..common import Setting

# settings
if TYPE_CHECKING:
    from .shape        import Zone, Surface
    from .construction import Construction

# ---------------------------------------------------------------------------- #
#                                SOURCE SYSTEMS                                #
# ---------------------------------------------------------------------------- #

class Fuel(str, Enum):
    
    ELECTRICITY = "Electricity"
    NATURALGAS  = "NaturalGas"
    PROPANE     = "Propane"
    FUELOILNO1  = "FuelOilNo1"
    FUELOILNO2  = "FuelOilNo2"
    COAL        = "Coal"
    DIESEL      = "Diesel"
    GASOLINE    = "Gasoline"
    OTHERFUEL1  = "OtherFuel1"
    OTHERFUEL2  = "OtherFuel2"
    
    def __str__(self) -> str:
        return self.value  


def _evaluate_rating_curve(
    curve:IdfObject,
    x:int|float,
    y:int|float|None=None,
    ) -> float:

    # EnergyPlus 26.2 CurveManager: input and output limits of polynomial curves.
    # https://bigladdersoftware.com/epx/docs/26-2/input-output-reference/group-performance-curves.html
    x = min(max(x, curve["Minimum Value of x"]), curve["Maximum Value of x"])
    terms = {
        "Coefficient1 Constant": 1,
        "Coefficient2 x": x,
    }
    if curve.idd.name != "Curve:Linear":
        terms["Coefficient3 x**2"] = x**2

    if curve.idd.name == "Curve:Cubic":
        terms["Coefficient4 x**3"] = x**3
    elif curve.idd.name == "Curve:Biquadratic":
        y = min(max(y, curve["Minimum Value of y"]), curve["Maximum Value of y"])
        terms.update({
            "Coefficient4 y": y,
            "Coefficient5 y**2": y**2,
            "Coefficient6 x*y": x*y,
        })

    value = sum(curve[key] * term for key, term in terms.items())
    if curve["Minimum Curve Output"] is not None:
        value = max(value, curve["Minimum Curve Output"])
    if curve["Maximum Curve Output"] is not None:
        value = min(value, curve["Maximum Curve Output"])

    return value


def _convert_rating(
    capacity:int|float|None,
    cop:int|float,
    capacity_modifier:float,
    eir_modifier:float,
    ) -> tuple[int|float|None, float]:

    # Q(test) = Q(ref) * capacity_modifier
    # P(test) = Q(test) / COP(ref) * eir_modifier
    if not all(math.isfinite(value) and value > 0 for value in (capacity_modifier, eir_modifier)):
        raise ValueError("Invalid capacity or EIR modifier at the prescribed rating condition.")

    return (
        capacity / capacity_modifier if capacity is not None else None,
        cop * eir_modifier,
    )


class SourceSystem(ABC):

    @abstractmethod
    def to_idf_main_object(
        self,
        group:SourceGroup,
        index:int,
        ) -> list[IdfObject]: ...
    
    def to_idf_object(self) -> list[IdfObject]:

        for group_type in (
            HotWaterSourceGroup,
            SteamSourceGroup,
            ChilledWaterSourceGroup,
            RefrigerantSourceGroup,
            ):

            if isinstance(self, group_type.supported_sources):
                if group_type is ChilledWaterSourceGroup:
                    group = group_type(self.name, [self], [], "variable")
                else:
                    group = group_type(self.name, [self])
                group._direct_source = self
                return group.to_idf_object()
            
    """ idf-related naming rules
    """
    
    @property
    def idf_objname(self) -> str:
        return f"{type(self).__name__}_named_{self.name}"
    
    def idf_get_objname(
        self,
        group:SourceGroup|None=None,
        index:int=0,
        ) -> str:

        if group is None or group._direct_source is self:
            return self.idf_objname

        return f"{self.idf_objname}_in_{group.name}_{index+1}"

    def idf_get_objtypename(self, group:SourceGroup) -> str:
        return self.idf_objtypename

    def idf_get_capacity(self, group:SourceGroup) -> int|float|None:
        return self.capacity

    @property
    def idf_fluidname(self) -> str:

        if isinstance(self, Boiler):
            return "Water"

        elif isinstance(self, SteamBoiler):
            return "Steam"

        elif isinstance(self, (Chiller, DirectFiredAbsorptionChiller)):
            return "ChilledWater"
    
    def idf_get_inletnodename(
        self,
        group:SourceGroup|None=None,
        index:int=0,
        ) -> str:

        return f"{self.idf_get_objname(group, index)} {self.idf_fluidname} InletNode"
    
    def idf_get_outletnodename(
        self,
        group:SourceGroup|None=None,
        index:int=0,
        ) -> str:

        return f"{self.idf_get_objname(group, index)} {self.idf_fluidname} OutletNode"
    
    @property
    @abstractmethod
    def idf_objtypename(self) -> str: ...
    
    @property
    def idf_loopname(self) -> str:
        return f"Loop_for_{self.name}"
    
    @property
    def idf_demandbranchlistname(self) -> str:
        return f"{self.idf_loopname} Demand BranchList"
    
    @property
    def idf_demandsplittername(self) -> str:
        return f"{self.idf_loopname} Demand Splitter"
    
    @property
    def idf_demandmixername(self) -> str:
        return f"{self.idf_loopname} Demand Mixer"
    
    @property
    def idf_supplybranchlistname(self) -> str:
        return f"{self.idf_loopname} Supply BranchList"
    
    @property
    def idf_supplysplittername(self) -> str:
        return f"{self.idf_loopname} Supply Splitter"
    
    @property
    def idf_supplymixername(self) -> str:
        return f"{self.idf_loopname} Supply Mixer"
    
    @property
    def idf_terminalunitlistname(self) -> str:
        return f"Terminal_Units_for_{self.idf_objname}"

class HeatPump(SourceSystem):
    
    def __init__(self,
        name:str,
        fuel            :str|Fuel ,
        heating_cop     :int|float,
        cooling_cop     :int|float,
        heating_capacity:int|float|None=None,
        cooling_capacity:int|float|None=None,
        *,
        net_rating:bool=False,
        ) -> None:
        
        # user properties
        self.name = name
        
        # fundamental properties
        self.fuel = Fuel(fuel)
        self.heating_cop = heating_cop
        self.cooling_cop = cooling_cop
        self.heating_capacity = heating_capacity
        self.cooling_capacity = cooling_capacity
        self.net_rating = net_rating

    @property
    def heatable(self) -> bool:
        return self.heating_capacity != 0

    @property
    def coolable(self) -> bool:
        return self.cooling_capacity != 0

    
    """ idf-related
    """  
    
    @property
    def idf_objtypename(self) -> str: 
        return "AirConditioner:VariableRefrigerantFlow"
    
    def convert_rating(self,
        mode:str,
        indoor_temperature:int|float,
        outdoor_temperature:int|float,
        outdoor_wetbulb_temperature:int|float|None=None,
        ) -> tuple[int|float|None, float]:

        # EnergyPlus 26.2, HVACVariableRefrigerantFlow.cc:
        # choose the low-/high-temperature branch independently for CAPFT and EIRFT.
        # https://github.com/NatLabRockies/EnergyPlus/blob/v26.2.0/src/EnergyPlus/HVACVariableRefrigerantFlow.cc
        group = RefrigerantSourceGroup(self.name, [self])
        objects = self.to_idf_main_object(group, 0)
        curves = {
            obj["Name"].rsplit(":", 1)[-1]: obj
            for obj in objects if obj.idd.name.startswith("Curve:")
        }
        component = next(obj for obj in objects if obj.idd.name == self.idf_objtypename)

        if mode == "Heating":
            capacity, cop = self.heating_capacity, self.heating_cop
            if component["Heating Performance Curve Outdoor Temperature Type"] == "WetBulbTemperature":
                if outdoor_wetbulb_temperature is None:
                    raise ValueError("Heating rating requires outdoor wet-bulb temperature.")
                outdoor_temperature = outdoor_wetbulb_temperature
        elif mode == "Cooling":
            capacity, cop = self.cooling_capacity, self.cooling_cop
        else:
            raise ValueError(f"Unexpected heat pump rating mode: {mode}.")

        def get_modifier(kind:str) -> float:
            boundary = _evaluate_rating_curve(curves[f"{mode}{kind}Boundary"], indoor_temperature)
            region = "HighTemp" if outdoor_temperature > boundary else "LowTemp"
            return _evaluate_rating_curve(curves[f"{mode}{kind}MF_{region}"], indoor_temperature, outdoor_temperature)

        return _convert_rating(
            capacity, cop, get_modifier("Capa"),
            get_modifier("EIR") * _evaluate_rating_curve(curves[f"{mode}EIRMF_LowPLR"], 1),
        )

    def to_idf_main_object(self, group:SourceGroup, index:int) -> list[IdfObject]:
    
        curve_obj = [
            # Cooling capacity related
            IdfObject("Curve:Biquadratic",[
                f"Curve_for_{self.idf_get_objname(group, index)}:CoolingCapaMF_LowTemp",
                0.576882692, 0.017447952, 0.000583269, -1.76324E-06, -7.474E-09, -1.30413E-07,
                15, 24, -5, 23, None, None, "Temperature", "Temperature", "Dimensionless",
            ]),
            IdfObject("Curve:Cubic",[
                f"Curve_for_{self.idf_get_objname(group, index)}:CoolingCapaBoundary",
                25.73473775, -0.03150043, -0.01416595, 0,
                11, 30, None, None, "Temperature",
            ]),
            IdfObject("Curve:Biquadratic",[
                f"Curve_for_{self.idf_get_objname(group, index)}:CoolingCapaMF_HighTemp",
                0.6867358, 0.0207631, 0.0005447, -0.0016218, -4.259E-07, -0.0003392,
                15, 24, 16, 43, None, None, "Temperature", "Temperature", "Dimensionless",
            ]),
            # Cooling EIR related
            IdfObject("Curve:Biquadratic",[
                f"Curve_for_{self.idf_get_objname(group, index)}:CoolingEIRMF_LowTemp",
                0.989010541, -0.02347967, 0.000199711, 0.005968336, -1.0289E-07, -0.00015686,
                15, 24, -5, 23, None, None, "Temperature", "Temperature", "Dimensionless",
            ]),
            IdfObject("Curve:Cubic",[
                f"Curve_for_{self.idf_get_objname(group, index)}:CoolingEIRBoundary",
                25.73473775, -0.03150043, -0.01416595, 0,
                15, 24, None, None, "Temperature",
            ]),
            IdfObject("Curve:Biquadratic",[
                f"Curve_for_{self.idf_get_objname(group, index)}:CoolingEIRMF_HighTemp",
                0.14351470, 0.01860035, -0.0003954, 0.02485219, 0.00016329, -0.0006244,
                15, 24, 16, 43, None, None, "Temperature", "Temperature", "Dimensionless",
            ]),
            IdfObject("Curve:Cubic",[
                f"Curve_for_{self.idf_get_objname(group, index)}:CoolingEIRMF_LowPLR",
                0.4628123, -1.0402406, 2.17490997, -0.5974817,
                0, 1, None, None, "Temperature", "Capacity",
            ]),
            IdfObject("Curve:Linear",[
                f"Curve_for_{self.idf_get_objname(group, index)}:CoolingEIRMF_HighPLR",
                1.0, 0.0,
                1.0, 1.5,
            ]),
            # Cooling multi-unit related
            IdfObject("Curve:Linear",[
                f"Curve_for_{self.idf_get_objname(group, index)}:CoolingCombCorrection",
                0.618055, 0.381945,
                1.0, 1.5,
            ]),
            IdfObject("Curve:Linear",[
                f"Curve_for_{self.idf_get_objname(group, index)}:CoolingPLRCorrelation",
                0.85, 0.15,
                0.0, 1.0,
            ]),
            # Heating capacity related
            IdfObject("Curve:Biquadratic",[
                f"Curve_for_{self.idf_get_objname(group, index)}:HeatingCapaMF_LowTemp",
                1.014599599, -0.002506703, -0.000141599, 0.026931595, 1.83538E-06, -0.000358147,
                15, 27, -20, 15, None, None, "Temperature", "Temperature", "Dimensionless",
            ]),
            IdfObject("Curve:Cubic",[
                f"Curve_for_{self.idf_get_objname(group, index)}:HeatingCapaBoundary",
                -7.6000882, 3.05090016, -0.1162844, 0.0,
                15, 27, None, None, "Temperature",
            ]),
            IdfObject("Curve:Biquadratic",[
                f"Curve_for_{self.idf_get_objname(group, index)}:HeatingCapaMF_HighTemp",
                1.161134821, 0.027478868, -0.00168795, 0.001783378, 2.03208E-06, -6.8969E-05,
                15, 27, -10, 15, None, None, "Temperature", "Temperature", "Dimensionless",
            ]),
            # Heating EIR related
            IdfObject("Curve:Biquadratic",[
                f"Curve_for_{self.idf_get_objname(group, index)}:HeatingEIRMF_LowTemp",
                0.87465501, -0.01319754, 0.00110307, -0.0133118, 0.00089017, -0.00012766,
                15, 27, -20, 12, None, None, "Temperature", "Temperature", "Dimensionless",
            ]),
            IdfObject("Curve:Cubic",[
                f"Curve_for_{self.idf_get_objname(group, index)}:HeatingEIRBoundary",
                -7.6000882, 3.05090016, -0.1162844, 0.0,
                15, 27, -20, 15, "Temperature",
            ]),
            IdfObject("Curve:Biquadratic",[
                f"Curve_for_{self.idf_get_objname(group, index)}:HeatingEIRMF_HighTemp",
                2.504005146, -0.05736767, 4.07336E-05, -0.12959669, 0.00135839, 0.00317047,
                15, 27, -10, 15, None, None, "Temperature", "Temperature", "Dimensionless",
            ]),
            IdfObject("Curve:Cubic",[
                f"Curve_for_{self.idf_get_objname(group, index)}:HeatingEIRMF_LowPLR",
                0.1400093, 0.6415002, 0.1339047, 0.0845859,
                0, 1, None, None, "Dimensionless", "Dimensionless",
            ]),
            IdfObject("Curve:Quadratic",[
                f"Curve_for_{self.idf_get_objname(group, index)}:HeatingEIRMF_HighPLR",
                2.4294355, -2.235887, 0.8064516,
                1.0, 1.5,
            ]),
            # Heating multi-unit related
            IdfObject("Curve:Linear",[
                f"Curve_for_{self.idf_get_objname(group, index)}:HeatingCombCorrection",
                0.96034, 0.03966,
                1.0, 1.5,
            ]),
            IdfObject("Curve:Linear",[
                f"Curve_for_{self.idf_get_objname(group, index)}:HeatingPLRCorrelation",
                0.85, 0.15,
                0.0, 1.0,
            ]),
        ]

        electric = self.fuel == Fuel.ELECTRICITY
        defrost_curve = f"Curve_for_{self.idf_get_objname(group, index)}:DefrostEIR"
        if electric:
            # Native reverse-cycle defrost power / rated heating capacity.
            # https://bigladdersoftware.com/epx/docs/26-2/engineering-reference/variable-refrigerant-flow-heat-pumps.html
            curve_obj.append(IdfObject("Curve:Biquadratic", [
                defrost_curve, 1 / self.heating_cop, 0, 0, 0, 0, 0,
                0, 40, -100, 100, None, None,
                "Temperature", "Temperature", "Dimensionless",
            ]))

        # EnergyPlus 26.2 VRF gross rated capacity must be positive or Autosize.
        # https://bigladdersoftware.com/epx/docs/26-2/input-output-reference/group-variable-refrigerant-flow-equipment.html
        # A disabled mode has no terminal coil; 0.1 W is an IDF-only placeholder.
        outdoor_obj = [
            IdfObject("AirConditioner:VariableRefrigerantFlow",{
                # specifications
                "Heat Pump Name": self.idf_get_objname(group, index),
                "Availability Schedule Name": "ALLON",
                "Gross Rated Total Cooling Capacity": 0.1 if self.cooling_capacity == 0 else (self.cooling_capacity if self.cooling_capacity is not None else "autosize"),
                "Gross Rated Cooling COP": self.cooling_cop,
                "Fuel Type": self.fuel.value,
                # Cooling Curves
                "Cooling Capacity Ratio Modifier Function of Low Temperature Curve Name": f"Curve_for_{self.idf_get_objname(group, index)}:CoolingCapaMF_LowTemp",
                "Cooling Capacity Ratio Boundary Curve Name": f"Curve_for_{self.idf_get_objname(group, index)}:CoolingCapaBoundary",
                "Cooling Capacity Ratio Modifier Function of High Temperature Curve Name": f"Curve_for_{self.idf_get_objname(group, index)}:CoolingCapaMF_HighTemp",
                "Cooling Energy Input Ratio Modifier Function of Low Temperature Curve Name": f"Curve_for_{self.idf_get_objname(group, index)}:CoolingEIRMF_LowTemp",
                "Cooling Energy Input Ratio Boundary Curve Name": f"Curve_for_{self.idf_get_objname(group, index)}:CoolingEIRBoundary",
                "Cooling Energy Input Ratio Modifier Function of High Temperature Curve Name": f"Curve_for_{self.idf_get_objname(group, index)}:CoolingEIRMF_HighTemp",
                "Cooling Energy Input Ratio Modifier Function of Low Part-Load Ratio Curve Name": f"Curve_for_{self.idf_get_objname(group, index)}:CoolingEIRMF_LowPLR",
                "Cooling Energy Input Ratio Modifier Function of High Part-Load Ratio Curve Name": f"Curve_for_{self.idf_get_objname(group, index)}:CoolingEIRMF_HighPLR",
                "Cooling Combination Ratio Correction Factor Curve Name": f"Curve_for_{self.idf_get_objname(group, index)}:CoolingCombCorrection",
                "Cooling Part-Load Fraction Correlation Curve Name": f"Curve_for_{self.idf_get_objname(group, index)}:CoolingPLRCorrelation",
                # Heating Curves
                "Gross Rated Heating Capacity": 0.1 if self.heating_capacity == 0 else (self.heating_capacity if self.heating_capacity is not None else "autosize"),
                "Gross Rated Heating COP": self.heating_cop,
                "Heating Capacity Ratio Modifier Function of Low Temperature Curve Name": f"Curve_for_{self.idf_get_objname(group, index)}:HeatingCapaMF_LowTemp",
                "Heating Capacity Ratio Boundary Curve Name": f"Curve_for_{self.idf_get_objname(group, index)}:HeatingCapaBoundary",
                "Heating Capacity Ratio Modifier Function of High Temperature Curve Name": f"Curve_for_{self.idf_get_objname(group, index)}:HeatingCapaMF_HighTemp",
                "Heating Energy Input Ratio Modifier Function of Low Temperature Curve Name": f"Curve_for_{self.idf_get_objname(group, index)}:HeatingEIRMF_LowTemp",
                "Heating Energy Input Ratio Boundary Curve Name": f"Curve_for_{self.idf_get_objname(group, index)}:HeatingEIRBoundary",
                "Heating Energy Input Ratio Modifier Function of High Temperature Curve Name": f"Curve_for_{self.idf_get_objname(group, index)}:HeatingEIRMF_HighTemp",
                "Heating Energy Input Ratio Modifier Function of Low Part-Load Ratio Curve Name": f"Curve_for_{self.idf_get_objname(group, index)}:HeatingEIRMF_LowPLR",
                "Heating Energy Input Ratio Modifier Function of High Part-Load Ratio Curve Name": f"Curve_for_{self.idf_get_objname(group, index)}:HeatingEIRMF_HighPLR",
                "Heating Combination Ratio Correction Factor Curve Name": f"Curve_for_{self.idf_get_objname(group, index)}:HeatingCombCorrection",
                "Heating Part-Load Fraction Correlation Curve Name": f"Curve_for_{self.idf_get_objname(group, index)}:HeatingPLRCorrelation",
                # E+ native crankcase: 33 W per compressor, two compressors per physical outdoor unit.
                # One equivalent compressor: all heaters on only when the group is off.
                # https://bigladdersoftware.com/epx/docs/26-2/input-output-reference/group-variable-refrigerant-flow-equipment.html
                "Crankcase Heater Power per Compressor": 66 * len(group.systems),
                "Number of Compressors": 1,
                "Ratio of Compressor Size to Total Compressor Capacity": 1,
                "Maximum Outdoor Dry-bulb Temperature for Crankcase Heater": 5,
                "Defrost Strategy": "ReverseCycle" if electric else "Resistive",
                "Defrost Control": "Timed",
                "Defrost Time Period Fraction": 0.058333 if electric else 0,
                "Resistive Defrost Heater Capacity": 0,
                # GHP: assume recovered engine heat offsets frosting/defrost.
                "Maximum Outdoor Dry-bulb Temperature for Defrost Operation": 5 if electric else -100,
                **({"Defrost Energy Input Ratio Modifier Function of Temperature Curve Name": defrost_curve}
                   if electric else {}),
                # others
                "Master Thermostat Priority Control Type": "LoadPriority",
                # connections
                "Zone Terminal Unit List Name": group.idf_terminalunitlistname,
            })
        ]
        
        # When cooling is disabled, do not size heating from the dummy
        # cooling capacity. SizeVRF otherwise locks it to cooling × ratio.
        # https://github.com/NatLabRockies/EnergyPlus/blob/v26.2.0/src/EnergyPlus/HVACVariableRefrigerantFlow.cc
        if self.cooling_capacity == 0 and self.heating_capacity is None:
            outdoor_obj[0]["Rated Heating Capacity Sizing Ratio"] = None

        return curve_obj + outdoor_obj
    

class HydronicHeatPump(SourceSystem):

    def __init__(self,
        name:str,
        heating_cop     :int|float,
        cooling_cop     :int|float,
        heating_capacity:int|float|None=None,
        cooling_capacity:int|float|None=None,
        *,
        pump_efficiency:int|float=0.9,
        ) -> None:

        # user properties
        self.name = name

        # fundamental properties
        self.heating_cop = heating_cop
        self.cooling_cop = cooling_cop
        self.heating_capacity = heating_capacity
        self.cooling_capacity = cooling_capacity

        # additional properties
        self.pump_efficiency = pump_efficiency

    @property
    def idf_fluidname(self) -> str:
        return "Water"

    def idf_get_mode(self, group:SourceGroup) -> str:

        if isinstance(group, HotWaterSourceGroup):
            return "Heating"
        if isinstance(group, ChilledWaterSourceGroup):
            return "Cooling"
        raise TypeError(
            "A hydronic heat pump requires a hot water or chilled water source group."
        )

    def idf_get_objtypename(self, group:SourceGroup) -> str:

        return f"{self.idf_objtypename}:{self.idf_get_mode(group)}"

    def idf_get_capacity(self, group:SourceGroup) -> int|float|None:

        if self.idf_get_mode(group) == "Heating":
            return self.heating_capacity
        return self.cooling_capacity

    def idf_get_cop(self, group:SourceGroup) -> int|float:

        if self.idf_get_mode(group) == "Heating":
            return self.heating_cop
        return self.cooling_cop

    def idf_get_load_flow_rate(self, group:SourceGroup) -> int|float|str:

        capacity = self.idf_get_capacity(group)
        if capacity is None:
            return "autosize"
        temperature_difference = 10 if self.idf_get_mode(group) == "Heating" else 4
        return capacity / (1000 * 4180 * temperature_difference)

    def to_idf_object(self) -> list[IdfObject]:

        raise TypeError(
            "Connect a hydronic heat pump through HotWaterSourceGroup or ChilledWaterSourceGroup."
        )


class AirSourceHeatPump(HydronicHeatPump):

    @property
    def idf_objtypename(self) -> str:
        return "HeatPump:PlantLoop:EIR"

    def to_idf_curve_object(self, group:SourceGroup, index:int) -> list[IdfObject]:

        curve_name = f"Curve_for_{self.idf_get_objname(group, index)}"

        # EnergyPlus 26.2: PlantLoopHeatPump_EIR_LargeOffice-2-AWHP-AuxBoiler-Pri-Sec-4PipeBeam.idf
        # x: leaving water temperature; y: outdoor dry-bulb temperature.
        if self.idf_get_mode(group) == "Heating":
            reference_x, reference_y = 45, 7
            limits = [15, 70, -17, 37.22]
            coefficients = [
                (0.794900878202383, 0.00388524034840032, -0.0000575169230965453,
                 0.0278109488428528, 0.000318168, -0.000130572089253355),
                (0.530730392560108, 0.00655164780603528, 0.000263599226028026,
                 -0.03620668194737, 0.00126617163409192, -0.000791224057761721),
            ]
        else:
            reference_x, reference_y = 7, 35
            limits = [2, 20, 4.2, 37]
            coefficients = [
                (1.06722728893252, 0.0460678063570057, 0.00034604993757372,
                 -0.0069704934525177, -0.0000288618548923695, -0.000475762640861958),
                (0.440305821838175, -0.0241323110030793, 0.000537914626055751,
                 0.0118716162533228, 0.000305785618883187, -0.000617329632749052),
            ]

        reference = (1, reference_x, reference_x ** 2,
                     reference_y, reference_y ** 2, reference_x * reference_y)
        curves = []
        for suffix, values, minimum, maximum in zip(
            ("CapacityTemp", "EIRTemp"), coefficients, (0, 0.4), (1.55, 1.48),
            ):
            normalization = sum(value * term for value, term in zip(values, reference))
            curves.append(
                IdfObject("Curve:Biquadratic", [
                    f"{curve_name}:{suffix}",
                    *(value / normalization for value in values),
                    *limits,
                    minimum / normalization, maximum / normalization,
                    "Temperature", "Temperature", "Dimensionless",
                ]),
            )

        curves.append(
            IdfObject("Curve:Quadratic", [
                f"{curve_name}:EIRPLR", 1, 0, 0, 0, 1,
            ]),
        )

        if self.idf_get_mode(group) == "Heating":
            for suffix, values in (
                ("DefrostFrequency", (0.71582, -0.024822, 0)),
                ("DefrostLoad", (0.08286, -0.007812, 0)),
                ("DefrostEnergy", (0.03423, -0.00072, 0)),
                ):
                curves.append(
                    IdfObject("Curve:Quadratic", [
                        f"{curve_name}:{suffix}", *values, -30, 10.60675883,
                    ]),
                )

        return curves

    def convert_heating_rating(self,
        load_temperature:int|float,
        outdoor_temperature:int|float,
        ) -> tuple[int|float|None, float]:

        group = HotWaterSourceGroup(self.name, [self])
        curves = {
            obj["Name"].rsplit(":", 1)[-1]: obj
            for obj in self.to_idf_curve_object(group, 0)
        }

        # 「고효율에너지기자재 보급촉진에 관한 규정」 별표 2, §3.3–3.4.
        # A7/W45 rating is measured at stabilized conditions; defrost is a separate test.
        # https://www.law.go.kr/LSW/flDownload.do?flSeq=155582041#page=250
        # Keep native TimedEmpirical defrost during simulation only.
        capacity_modifier = _evaluate_rating_curve(curves["CapacityTemp"], load_temperature, outdoor_temperature)
        eir_modifier = (
            _evaluate_rating_curve(curves["EIRTemp"], load_temperature, outdoor_temperature)
            * _evaluate_rating_curve(curves["EIRPLR"], 1)
        )
        return _convert_rating(self.heating_capacity, self.heating_cop, capacity_modifier, eir_modifier)

    def to_idf_main_object(self, group:SourceGroup, index:int) -> list[IdfObject]:

        objname = self.idf_get_objname(group, index)
        curve_name = f"Curve_for_{objname}"
        capacity = self.idf_get_capacity(group)

        component = IdfObject(self.idf_get_objtypename(group), {
            "Name": objname,
            "Load Side Inlet Node Name": self.idf_get_inletnodename(group, index),
            "Load Side Outlet Node Name": self.idf_get_outletnodename(group, index),
            "Condenser Type": "AirSource",
            "Source Side Inlet Node Name": f"{objname} Source InletNode",
            "Source Side Outlet Node Name": f"{objname} Source OutletNode",
            "Load Side Reference Flow Rate": self.idf_get_load_flow_rate(group),
            "Source Side Reference Flow Rate": "autosize",
            "Reference Capacity": capacity if capacity is not None else "autosize",
            "Reference Coefficient of Performance": self.idf_get_cop(group),
            "Sizing Factor": group.sizing_factor(index),
            "Capacity Modifier Function of Temperature Curve Name": f"{curve_name}:CapacityTemp",
            "Electric Input to Output Ratio Modifier Function of Temperature Curve Name": f"{curve_name}:EIRTemp",
            "Electric Input to Output Ratio Modifier Function of Part Load Ratio Curve Name": f"{curve_name}:EIRPLR",
            "Control Type": "Setpoint" if self.idf_get_mode(group) == "Cooling" else "Load",
            "Flow Mode": "ConstantFlow",
            "Minimum Part Load Ratio": 0.2,
        }, ignore_default=False)

        if self.idf_get_mode(group) == "Heating":
            component.update({
                "Heat Pump Sizing Method": "HeatingCapacity",
                "Minimum Source Inlet Temperature": -25,
                "Maximum Source Inlet Temperature": 35,
                "Maximum Outdoor Dry Bulb Temperature For Defrost Operation": 10.60675883,
                "Heat Pump Defrost Control": "TimedEmpirical",
                "Heat Pump Defrost Time Period Fraction": 0.1166667,
                "Timed Empirical Defrost Frequency Curve Name": f"{curve_name}:DefrostFrequency",
                "Timed Empirical Defrost Heat Load Penalty Curve Name": f"{curve_name}:DefrostLoad",
                "Timed Empirical Defrost Heat Input Energy Fraction Curve Name": f"{curve_name}:DefrostEnergy",
            })

        return self.to_idf_curve_object(group, index) + [
            IdfObject("OutdoorAir:Node", {
                "Name": f"{objname} Source InletNode",
                "Height Above Ground": -1,
            }, ignore_default=False),
            component,
        ]


class WaterSourceHeatPump(HydronicHeatPump):
    
    SOURCE_TEMPERATURE_HEATING = 10
    SOURCE_TEMPERATURE_COOLING = 15
    SOURCE_TEMPERATURE_DIFFERENCE_HEATING = 5
    SOURCE_TEMPERATURE_DIFFERENCE_COOLING = 5

    @property
    def idf_objtypename(self) -> str:
        return "HeatPump:WaterToWater:EquationFit"

    def to_idf_curve_object(self, group:SourceGroup, index:int) -> list[IdfObject]:

        curve_name = f"Curve_for_{self.idf_get_objname(group, index)}"

        # EnergyPlus 26.2: WWHPSimpleAuto.idf.
        # w/x: entering load/source temperature in K divided by 283.15.
        # y/z: load/source flow ratio.
        if self.idf_get_mode(group) == "Heating":
            reference = (
                1, (40 + 273.15) / 283.15,
                (self.SOURCE_TEMPERATURE_HEATING + 273.15) / 283.15,
                1, 1,
            )
            coefficients = [
                (-3.33491153, -0.51451946, 4.51592706, 0.01797107, 0.155797661),
                (-8.93121751, 8.57035762, 1.29660976, -0.21629222, 0.033862378),
            ]
        else:
            reference = (
                1, (12 + 273.15) / 283.15,
                (self.SOURCE_TEMPERATURE_COOLING + 273.15) / 283.15,
                1, 1,
            )
            coefficients = [
                (-1.52030596, 3.46625667, -1.32267797, 0.09395678, 0.038975504),
                (-8.59564386, 0.96265085, 8.69489229, 0.02501669, -0.20132665),
            ]

        curves = []
        for suffix, values in zip(("Capacity", "Power"), coefficients):
            normalization = sum(value * term for value, term in zip(values, reference))
            curves.append(
                IdfObject("Curve:QuadLinear", [
                    f"{curve_name}:{suffix}",
                    *(value / normalization for value in values),
                    -100, 100, -100, 100, 0, 100, 0, 100,
                    0, 38 / normalization,
                ]),
            )

        return curves

    def to_idf_main_object(self, group:SourceGroup, index:int, *, source_temperature:int|float|tuple[float,...]|None=None) -> list[IdfObject]:

        objname = self.idf_get_objname(group, index)
        mode = self.idf_get_mode(group)
        capacity = self.idf_get_capacity(group)
        cop = self.idf_get_cop(group)
        source_flow_rate = self.idf_get_source_flow_rate(group)

        return self.to_idf_curve_object(group, index) + self.to_idf_source_loop_object(group, index, source_temperature=source_temperature) + [
            IdfObject(self.idf_get_objtypename(group), {
                "Name": objname,
                "Source Side Inlet Node Name": f"{objname} Source InletNode",
                "Source Side Outlet Node Name": f"{objname} Source OutletNode",
                "Load Side Inlet Node Name": self.idf_get_inletnodename(group, index),
                "Load Side Outlet Node Name": self.idf_get_outletnodename(group, index),
                "Reference Load Side Flow Rate": self.idf_get_load_flow_rate(group),
                "Reference Source Side Flow Rate": source_flow_rate,
                f"Reference {mode} Capacity": capacity if capacity is not None else "autosize",
                f"Reference {mode} Power Consumption": capacity / cop if capacity is not None else "autosize",
                f"{mode} Capacity Curve Name": f"Curve_for_{objname}:Capacity",
                f"{mode} Compressor Power Curve Name": f"Curve_for_{objname}:Power",
                "Reference Coefficient of Performance": cop,
                "Sizing Factor": group.sizing_factor(index),
            }, ignore_default=False),
        ]

    def idf_get_source_capacity(self, group:SourceGroup) -> int|float|None:

        capacity = self.idf_get_capacity(group)
        if isinstance(group, HotWaterSourceGroup):
            if self.heating_cop <= 1:
                raise ValueError(
                    f"{type(self).__name__} '{self.name}': heating_cop must be greater than 1."
                )
            return None if capacity is None else capacity * (1 - 1 / self.heating_cop)

        return None if capacity is None else capacity * (1 + 1 / self.cooling_cop)

    def idf_get_source_flow_rate(self, group:SourceGroup) -> int|float|str:

        temperature_difference = (
            self.SOURCE_TEMPERATURE_DIFFERENCE_HEATING
            if isinstance(group, HotWaterSourceGroup)
            else self.SOURCE_TEMPERATURE_DIFFERENCE_COOLING
        )
        capacity = self.idf_get_source_capacity(group)
        return "autosize" if capacity is None else capacity / (
            1000 * 4180 * temperature_difference
        )

    def idf_get_source_temperature_schedule_name(self, group:SourceGroup, index:int) -> str:

        return f"{self.idf_get_objname(group, index)}:SourceTemperature"

    def to_idf_source_temperature_schedule(self,
        group:SourceGroup,
        index:int,
        temperature:int|float|tuple[float, ...]|None=None,
        ) -> IdfObject:

        # EnergyPlus 26.2 I/O Reference, PlantComponent:TemperatureSource:
        # Scheduled temperatures represent actual fluid supply, not the rating condition.
        # https://bigladdersoftware.com/epx/docs/26-2/input-output-reference/group-plant-equipment.html
        name = self.idf_get_source_temperature_schedule_name(group, index)
        mode = self.idf_get_mode(group)
        if temperature is None:
            temperature = self.SOURCE_TEMPERATURE_HEATING if mode == "Heating" else self.SOURCE_TEMPERATURE_COOLING

        if isinstance(temperature, (int, float)):
            return IdfObject("Schedule:Constant", [
                name, ScheduleType.TEMPERATURE.idf_objname, temperature,
            ])

        if len(temperature) != 12 or any(not math.isfinite(t) for t in temperature):
            raise ValueError("Source temperature requires twelve finite monthly values.")

        fields = [name, ScheduleType.TEMPERATURE.idf_objname]
        for month, value in enumerate(temperature, start=1):
            fields.extend([
                f"Through: {month}/{monthrange(Setting.DEFAULT_YEAR, month)[1]}",
                "For: AllDays", "Until: 24:00", value,
            ])
        return IdfObject("Schedule:Compact", fields)

    def to_idf_source_loop_object(self, group:SourceGroup, index:int, *, source_temperature:int|float|tuple[float,...]|None=None) -> list[IdfObject]:

        objname = self.idf_get_objname(group, index)
        loopname = f"SourceLoop_for_{objname}"
        exchanger_name = f"HeatExchanger_for_{objname}"
        pump_name = f"VSDPump_for_{loopname}"
        flow_rate = self.idf_get_source_flow_rate(group)

        components = self.to_idf_heat_exchanger_object(group, index) + [
            self.to_idf_source_temperature_schedule(group, index, source_temperature),
            IdfObject("Pump:VariableSpeed", {
                "Name": pump_name,
                # KICT/MOLIT (2014), Evaluation Method Standardization, pp.156–158, 223–225.
                "End-Use Subcategory": f"EPS_{self.idf_get_mode(group).upper()}",
                "Inlet Node Name": f"{loopname} Supply InletNode",
                "Outlet Node Name": f"{exchanger_name} InletNode",
                "Design Maximum Flow Rate": flow_rate,
                "Design Pump Head": 30000,
                "Design Power Consumption": "autosize",
                "Motor Efficiency": self.pump_efficiency,
                "Design Minimum Flow Rate": 0,
                "Pump Control Type": "Intermittent",
            }, ignore_default=False),
        ]

        branches = [
            IdfObject("Branch", {
                "Name": f"{loopname} Supply MainComponent",
                "Component 1 Object Type": "Pump:VariableSpeed",
                "Component 1 Name": pump_name,
                "Component 1 Inlet Node Name": f"{loopname} Supply InletNode",
                "Component 1 Outlet Node Name": f"{exchanger_name} InletNode",
                "Component 2 Object Type": self.idf_heat_exchanger_objtypename,
                "Component 2 Name": exchanger_name,
                "Component 2 Inlet Node Name": f"{exchanger_name} InletNode",
                "Component 2 Outlet Node Name": f"{exchanger_name} OutletNode",
            }, ignore_default=False),
            IdfObject("BranchList", {
                "Name": f"{loopname} Supply BranchList",
                "Branch 1 Name": f"{loopname} Supply MainComponent",
            }, ignore_default=False),
            IdfObject("Branch", {
                "Name": f"{loopname} Demand MainComponent",
                "Component 1 Object Type": self.idf_get_objtypename(group),
                "Component 1 Name": objname,
                "Component 1 Inlet Node Name": f"{objname} Source InletNode",
                "Component 1 Outlet Node Name": f"{objname} Source OutletNode",
            }, ignore_default=False),
            IdfObject("BranchList", {
                "Name": f"{loopname} Demand BranchList",
                "Branch 1 Name": f"{loopname} Demand MainComponent",
            }, ignore_default=False),
        ]

        loop_controls = [
            IdfObject("PlantEquipmentList", {
                "Name": f"{loopname} EquipmentList",
                "Equipment 1 Object Type": self.idf_heat_exchanger_objtypename,
                "Equipment 1 Name": exchanger_name,
            }, ignore_default=False),
            IdfObject("PlantEquipmentOperation:Uncontrolled", {
                "Name": f"{loopname} Operation",
                "Equipment List Name": f"{loopname} EquipmentList",
            }, ignore_default=False),
            IdfObject("PlantEquipmentOperationSchemes", {
                "Name": f"{loopname} OperationScheme",
                "Control Scheme 1 Object Type": "PlantEquipmentOperation:Uncontrolled",
                "Control Scheme 1 Name": f"{loopname} Operation",
                "Control Scheme 1 Schedule Name": "ALLON",
            }, ignore_default=False),
            IdfObject("SetpointManager:Scheduled", {
                "Name": f"{loopname} SetpointManager",
                "Control Variable": "Temperature",
                "Schedule Name": self.idf_get_source_temperature_schedule_name(group, index),
                "Setpoint Node or NodeList Name": f"{exchanger_name} OutletNode",
            }, ignore_default=False),
        ]

        # EPW-driven water/ground source loop only: antifreeze for low source temperatures.
        # ASHRAE Fundamentals 2017, Ch. 31, Table 5.
        # https://handbook.ashrae.org/Handbooks/F17/SI/f17_ch31/f17_ch31_si.aspx
        fluid_name = "EPS_Source_PropyleneGlycol30Percent"
        if source_temperature is not None:
            components.append(IdfObject("FluidProperties:GlycolConcentration", {
                "Name": fluid_name,
                "Glycol Type": "PropyleneGlycol",
                "Glycol Concentration": 0.3,
            }))

        loop = [
            IdfObject("PlantLoop", {
                "Name": loopname,
                "Fluid Type": "Water" if source_temperature is None else "UserDefinedFluidType",
                **({"User Defined Fluid Type": fluid_name} if source_temperature is not None else {}),
                "Plant Equipment Operation Scheme Name": f"{loopname} OperationScheme",
                "Loop Temperature Setpoint Node Name": f"{exchanger_name} OutletNode",
                "Maximum Loop Temperature": 60,
                "Minimum Loop Temperature": 0.1 if source_temperature is None else -10,
                "Maximum Loop Flow Rate": flow_rate,
                "Minimum Loop Flow Rate": 0,
                "Plant Loop Volume": "autocalculate",
                "Plant Side Inlet Node Name": f"{loopname} Supply InletNode",
                "Plant Side Outlet Node Name": f"{exchanger_name} OutletNode",
                "Plant Side Branch List Name": f"{loopname} Supply BranchList",
                "Demand Side Inlet Node Name": f"{objname} Source InletNode",
                "Demand Side Outlet Node Name": f"{objname} Source OutletNode",
                "Demand Side Branch List Name": f"{loopname} Demand BranchList",
                "Load Distribution Scheme": "UniformLoad",
            }, ignore_default=False),
            IdfObject("Sizing:Plant", {
                "Plant or Condenser Loop Name": loopname,
                "Loop Type": "Condenser",
                "Design Loop Exit Temperature": 20,
                "Loop Design Temperature Difference": (
                    self.SOURCE_TEMPERATURE_DIFFERENCE_HEATING
                    if isinstance(group, HotWaterSourceGroup)
                    else self.SOURCE_TEMPERATURE_DIFFERENCE_COOLING
                ),
            }, ignore_default=False),
        ]

        return components + branches + loop_controls + loop

    @property
    def idf_heat_exchanger_objtypename(self) -> str:
        return "PlantComponent:TemperatureSource"

    def to_idf_heat_exchanger_object(self, group:SourceGroup, index:int) -> list[IdfObject]:

        exchanger_name = f"HeatExchanger_for_{self.idf_get_objname(group, index)}"

        return [
            IdfObject(self.idf_heat_exchanger_objtypename, {
                "Name": exchanger_name,
                "Inlet Node": f"{exchanger_name} InletNode",
                "Outlet Node": f"{exchanger_name} OutletNode",
                "Design Volume Flow Rate": self.idf_get_source_flow_rate(group),
                "Temperature Specification Type": "Scheduled",
                "Source Temperature Schedule Name": self.idf_get_source_temperature_schedule_name(group, index),
            }, ignore_default=False),
        ]


class GroundSourceHeatPump(WaterSourceHeatPump):

    SOURCE_TEMPERATURE_HEATING = 5
    SOURCE_TEMPERATURE_COOLING = 25
    SOURCE_TEMPERATURE_DIFFERENCE_HEATING = 3

class CompressorType(str, Enum):
    
    TURBO         = "turbo"
    SCREW         = "screw"
    RECIPROCATING = "reciprocating"
    
    def __str__(self) -> str:
        return self.value

    def to_idf_curve_object(self,
        chiller:Chiller,
        group:SourceGroup|None=None,
        index:int=0,
        ) -> list[IdfObject]:
        
        # EnergyPlus v26.2.0, datasets/Chillers.idf (Chiller:Electric:EIR).
        # The following are the original reference curve coefficients and domains;
        # Chiller.to_idf_main_object normalizes their outputs at its rating point.
        match self.value:
            case "turbo"        : return [
                # DOE-2 Centrifugal/5.50COP
                # https://github.com/NatLabRockies/EnergyPlus/blob/v26.2.0/datasets/Chillers.idf#L11168-L11246
                IdfObject("Curve:Biquadratic", [
                    f"Curve_for_{chiller.idf_get_objname(group, index)}:CoolingCapaTemp",
                    0.257896, 0.0389016, -0.00021708, 0.0468684, -0.00094284, -0.00034344,
                    5, 10, 24, 35,
                ]),
                IdfObject("Curve:Biquadratic", [
                    f"Curve_for_{chiller.idf_get_objname(group, index)}:CoolingCOPTemp",
                    0.933884, -0.058212, 0.00450036, 0.00243, 0.000486, -0.001215,
                    5, 10, 24, 35,
                ]),
                IdfObject("Curve:Quadratic", [
                    f"Curve_for_{chiller.idf_get_objname(group, index)}:CoolingCOPPLR",
                    0.222903, 0.313387, 0.46371,
                    0, 1,
                ]),
            ]
            
            case "screw"        : return [
                # ElectricEIRChiller York YS 781kW/5.42COP/Valve (screw, slide valve)
                # https://github.com/NatLabRockies/EnergyPlus/blob/v26.2.0/datasets/Chillers.idf#L12065-L12145
                IdfObject("Curve:Biquadratic", [
                    f"Curve_for_{chiller.idf_get_objname(group, index)}:CoolingCapaTemp",
                    1.002148, 0.03300191, 0.000374167, -0.005925358, -0.00002599267, -0.0002172126,
                    4.44, 8.89, 15.56, 35,
                ]),
                IdfObject("Curve:Biquadratic", [
                    f"Curve_for_{chiller.idf_get_objname(group, index)}:CoolingCOPTemp",
                    0.4475957, -0.01054652, 0.000712687, 0.01158632, 0.000515151, -0.0009831355,
                    4.44, 8.89, 15.56, 35,
                ]),
                IdfObject("Curve:Quadratic", [
                    f"Curve_for_{chiller.idf_get_objname(group, index)}:CoolingCOPPLR",
                    0.2519108, 0.2756914, 0.4725826,
                    0.09, 1.01,
                ]),
            ]
            
            case "reciprocating": return [
                # DOE-2 Reciprocating/3.67COP
                # https://github.com/NatLabRockies/EnergyPlus/blob/v26.2.0/datasets/Chillers.idf#L11330-L11408
                IdfObject("Curve:Biquadratic", [
                    f"Curve_for_{chiller.idf_get_objname(group, index)}:CoolingCapaTemp",
                    0.507883, 0.145228, -0.00625644, -0.0011178, -0.0001296, -0.00028188,
                    5, 10, 24, 35,
                ]),
                IdfObject("Curve:Biquadratic", [
                    f"Curve_for_{chiller.idf_get_objname(group, index)}:CoolingCOPTemp",
                    1.03076, -0.103536, 0.00710208, 0.0093186, 0.00031752, -0.00104328,
                    5, 10, 24, 35,
                ]),
                IdfObject("Curve:Quadratic", [
                    f"Curve_for_{chiller.idf_get_objname(group, index)}:CoolingCOPPLR",
                    0.088065, 1.137742, -0.225806,
                    0, 1,
                ]),
            ]
            
    
class Chiller(SourceSystem):
    
    def __init__(self,
        name        :str               ,
        cop         :int|float         ,
        capacity    :int|float|None     ,
        compressor  :str|CompressorType ,
        coolingtower:CoolingTower|None=None,
        *,
        condenser_type:str="water",
        pump_efficiency:int|float=0.9,
        setpoint_temperature:int|float=6,
        ) -> None:
        
        if condenser_type not in ("air", "water"):
            raise ValueError("The condenser_type property must be 'air' or 'water' in Chiller.")
        if condenser_type == "air" and coolingtower is not None:
            raise ValueError("CoolingTower is not required for air-cooled Chiller.")
        if condenser_type == "water" and not isinstance(coolingtower, CoolingTower):
            raise ValueError("CoolingTower is required for water-cooled Chiller.")

        # user properties
        self.name = name
        
        # fundamental properties
        self.cop            = cop
        self.capacity       = capacity
        self.compressor     = CompressorType(compressor)
        self.condenser_type = condenser_type
        
        # connected source
        self.coolingtower = coolingtower
        
        # additional properties
        self.pump_efficiency = pump_efficiency
        self.setpoint_temperature = setpoint_temperature
        
    @property
    def idf_objtypename(self) -> str: 
        return "Chiller:Electric:EIR"
    
    def to_idf_air_curve_object(self, group:SourceGroup, index:int) -> list[IdfObject]:

        # ElectricEIRChiller Trane CGAM60 199kW/3.02COP (air-cooled scroll; common air-cooled shape)
        # https://github.com/NatLabRockies/EnergyPlus/blob/v26.2.0/datasets/AirCooledChiller.idf#L4524-L4615
        name = self.idf_get_objname(group, index)

        return [
            IdfObject("Curve:Biquadratic", [
                f"Curve_for_{name}:CoolingCapaTemp",
                1.0580308705, 0.0386840989, 0.0002236087,
                -0.0040725421, -0.0000915179, -0.0002962367,
                5.56, 10, 4.44, 46.11, 0.8269, 1.4205,
                "Temperature", "Temperature", "Dimensionless",
            ], ignore_default=True),
            IdfObject("Curve:Biquadratic", [
                f"Curve_for_{name}:CoolingCOPTemp",
                0.5249620434, -0.0115859498, 0.0004930722,
                0.0056510934, 0.0003923831, -0.0005911768,
                5.56, 10, 4.44, 46.11, 0.4558, 1.4432,
                "Temperature", "Temperature", "Dimensionless",
            ], ignore_default=True),
            IdfObject("Curve:Quadratic", [
                f"Curve_for_{name}:CoolingCOPPLR",
                0.0396, 0.7354, 0.2308,
                0.25, 1,
            ], ignore_default=True),
        ]

    @staticmethod
    def normalize_idf_curve_object(
        curve:IdfObject,
        x:int|float,
        y:int|float|None=None,
        ) -> None:

        # Electric:EIR requires temperature modifiers at rated temperatures
        # and the EIRFPLR modifier at PLR=1 to equal 1.0.
        # F_normalized(x,y) = F_original(x,y) / F_original(x_ref,y_ref).
        # https://github.com/NatLabRockies/EnergyPlus/blob/v26.2.0/src/EnergyPlus/ChillerElectricEIR.cc#L654-L684
        terms = {
            "Coefficient1 Constant": 1,
            "Coefficient2 x": x,
            "Coefficient3 x**2": x**2,
        }
        if y is not None:
            terms.update({
                "Coefficient4 y": y,
                "Coefficient5 y**2": y**2,
                "Coefficient6 x*y": x*y,
            })

        reference_value = sum(curve[key] * term for key, term in terms.items())
        if reference_value <= 0:
            raise ValueError(f"Invalid reference value of chiller curve {curve['Name']}.")

        for key in terms:
            curve[key] /= reference_value
        for key in ("Minimum Curve Output", "Maximum Curve Output"):
            if curve[key] is not None:
                curve[key] /= reference_value

    def to_idf_ice_curve_control_object(self,
        group:ChilledWaterSourceGroup,
        index:int,
        temperature_curves:list[IdfObject],
        ) -> list[IdfObject]:

        name = self.idf_get_objname(group, index)
        prefix = "ChillerIce_" + "".join(
            character
            if character.isascii() and character.isalnum()
            else f"_{ord(character):x}_"
            for character in name
        )
        condenser_sensor = (
            ("Environment", "Site Outdoor Air Drybulb Temperature")
            if self.condenser_type == "air"
            else (f"{name} Condenser InletNode", "System Node Temperature")
        )
        objects = [
            IdfObject("EnergyManagementSystem:Sensor", [
                f"{prefix}_Setpoint", f"{group.idf_loopname} SetpointTemperature", "Schedule Value",
            ]),
            IdfObject("EnergyManagementSystem:Sensor", [f"{prefix}_CondTemp", *condenser_sensor]),
        ]
        reset_lines, charge_lines = [], []
        # Representative charge-mode ratios at the existing -5 C setpoint.
        # This is not a calibrated manufacturer ice-making curve.
        for curve, suffix, multiplier in zip(temperature_curves, ("CapFT", "EIRFT"), (0.75, 1 / 0.70)):
            curve_name = curve["Name"]
            reference = IdfObject(curve.idd.name, list(curve.values()), ignore_default=True)
            reference["Name"] = f"{curve_name}:IceReference"
            variable = f"{prefix}_{suffix}"
            objects += [
                reference,
                IdfObject("EnergyManagementSystem:CurveOrTableIndexVariable", [
                    f"{variable}_Reference", reference["Name"],
                ]),
                IdfObject("EnergyManagementSystem:Actuator", [
                    variable, curve_name, "Curve", "Curve Result",
                ]),
            ]
            reset_lines.append(f"SET {variable} = Null")
            charge_lines += [
                f"  SET factor = @CurveValue {variable}_Reference {group.setpoint_temperature:g} {prefix}_CondTemp",
                f"  SET {variable} = factor * {multiplier:.12g}",
            ]

        return objects + [
            IdfObject("EnergyManagementSystem:Program", [
                f"{prefix}_Program", *reset_lines,
                f"IF {prefix}_Setpoint < 0", *charge_lines, "ENDIF",
            ]),
            IdfObject("EnergyManagementSystem:ProgramCallingManager", [
                f"{prefix}_Manager", "InsideHVACSystemIterationLoop", f"{prefix}_Program",
            ]),
        ]

    def convert_rating(self,
        chilled_water_temperature:int|float,
        condenser_temperature:int|float,
        ) -> tuple[int|float|None, float]:

        # Evaluate the normalized Q1 curves used by the actual Electric:EIR object.
        group = ChilledWaterSourceGroup(self.name, [self], [], "variable")
        objects = self.to_idf_main_object(group, 0)
        curves = {obj["Name"]: obj for obj in objects if obj.idd.name.startswith("Curve:")}
        component = next(obj for obj in objects if obj.idd.name == self.idf_objtypename)
        capacity_curve = curves[component["Cooling Capacity Function of Temperature Curve Name"]]
        eir_curve = curves[component["Electric Input to Cooling Output Ratio Function of Temperature Curve Name"]]
        plr_curve = curves[component["Electric Input to Cooling Output Ratio Function of Part Load Ratio Curve Name"]]

        # Cooling-tower fans and loop pumps are outside the Reference COP.
        # Air-cooled condenser fan power is already included in the Q1 curves.
        # https://bigladdersoftware.com/epx/docs/26-2/engineering-reference/chillers.html
        return _convert_rating(
            self.capacity, self.cop,
            _evaluate_rating_curve(capacity_curve, chilled_water_temperature, condenser_temperature),
            _evaluate_rating_curve(eir_curve, chilled_water_temperature, condenser_temperature)
            * _evaluate_rating_curve(plr_curve, 1),
        )

    def to_idf_main_object(self, group:SourceGroup, index:int) -> list[IdfObject]:

        # Common Electric:EIR rating conditions (water: DOE-2; air: Trane CGAM60).
        # Reference temperatures are rating points, not actual loop setpoints.
        reference_chilled_water_temperature = 6.67
        reference_condenser_temperature = 35 if self.condenser_type == "air" else 29.4

        ice_storage = isinstance(group, ChilledWaterSourceGroup) and any(
            isinstance(storage, IceStorage) for storage in group.storages
        )
        curve_obj = (
            self.to_idf_air_curve_object(group, index)
            if self.condenser_type == "air"
            else self.compressor.to_idf_curve_object(self, group, index)
        )
        for curve in curve_obj[:2]:
            self.normalize_idf_curve_object(curve, reference_chilled_water_temperature, reference_condenser_temperature)
        self.normalize_idf_curve_object(curve_obj[2], 1)

        if ice_storage:
            curve_obj += self.to_idf_ice_curve_control_object(group, index, curve_obj[:2])

        ice_properties = {"Leaving Chilled Water Lower Temperature Limit": -6} if ice_storage else {}

        if self.condenser_type == "air":
            component_obj = []
            condenser_properties = {
                "Minimum Part Load Ratio": 0.15,
                "Maximum Part Load Ratio": 1,
                "Optimum Part Load Ratio": 1,
                "Minimum Unloading Ratio": 0.25,
                "Condenser Type": "AirCooled",
                "Condenser Fan Power Ratio": 0,
                "Fraction of Compressor Electric Consumption Rejected by Condenser": 1,
                "Leaving Chilled Water Lower Temperature Limit": 2,
                "Chiller Flow Mode": "NotModulated",
                "Design Heat Recovery Water Flow Rate": 0,
            }
        else:
            component_obj = self.coolingtower.to_idf_object(self, group, index)
            # Minimum/maximum PLR and unloading from the same DOE-2/York curve sets.
            minimum_plr, maximum_plr, minimum_unloading = {
                CompressorType.TURBO:         (0.10, 1.00, 0.20),
                CompressorType.SCREW:         (0.09, 1.01, 0.09),
                CompressorType.RECIPROCATING: (0.10, 1.00, 0.20),
            }[self.compressor]
            condenser_properties = {
                "Minimum Part Load Ratio": minimum_plr,
                "Maximum Part Load Ratio": maximum_plr,
                "Optimum Part Load Ratio": 1,
                "Minimum Unloading Ratio": minimum_unloading,
                "Condenser Inlet Node Name" : f"{self.idf_get_objname(group, index)} Condenser InletNode" ,
                "Condenser Outlet Node Name": f"{self.idf_get_objname(group, index)} Condenser OutletNode",
                "Condenser Type": "WaterCooled",
            }

        component_obj.append(IdfObject(self.idf_objtypename, {
            "Name": self.idf_get_objname(group, index),
            "Sizing Factor": group.sizing_factor(index),
            "Reference Capacity": self.capacity if self.capacity is not None else "autosize",
            "Reference COP"     : self.cop,
            "Reference Leaving Chilled Water Temperature": reference_chilled_water_temperature,
            "Reference Entering Condenser Fluid Temperature": reference_condenser_temperature,
            "Reference Chilled Water Flow Rate"  : "autosize",
            "Reference Condenser Fluid Flow Rate": "autosize",
            "Cooling Capacity Function of Temperature Curve Name"                          : f"Curve_for_{self.idf_get_objname(group, index)}:CoolingCapaTemp",
            "Electric Input to Cooling Output Ratio Function of Temperature Curve Name"    : f"Curve_for_{self.idf_get_objname(group, index)}:CoolingCOPTemp",
            "Electric Input to Cooling Output Ratio Function of Part Load Ratio Curve Name": f"Curve_for_{self.idf_get_objname(group, index)}:CoolingCOPPLR",
            "Chilled Water Inlet Node Name" : f"{self.idf_get_objname(group, index)} ChilledWater InletNode" ,
            "Chilled Water Outlet Node Name": f"{self.idf_get_objname(group, index)} ChilledWater OutletNode",
            **condenser_properties,
            **ice_properties,
        }, ignore_default=True))

        return curve_obj + component_obj


class CoolingTower(ABC):
    
    def __init__(self,
        name    :str,
        capacity: int|float,
        *,
        pump_efficiency:int|float=0.9,
        ) -> None:
        
        # user properties
        self.name     = name
        
        # fundamental properties
        self.capacity       = capacity
        
        # additional properties
        self.pump_efficiency = pump_efficiency
        
    """ idf-related
    """
    
    def idf_get_objname(self, chiller:Chiller, group:SourceGroup|None=None, index:int=0) -> str:
        return f"CT_for_{chiller.idf_get_objname(group, index)}"
    
    def idf_get_loopname(self, chiller:Chiller, group:SourceGroup|None=None, index:int=0) -> str:
        return f"Loop_for_{self.idf_get_objname(chiller, group, index)}"
    
    def idf_get_demandbranchlistname(self, chiller:Chiller, group:SourceGroup|None=None, index:int=0) -> str:
        return f"{self.idf_get_loopname(chiller, group, index)} Demand BranchList"
    
    def idf_get_demandsplittername(self, chiller:Chiller, group:SourceGroup|None=None, index:int=0) -> str:
        return f"{self.idf_get_loopname(chiller, group, index)} Demand Splitter"
    
    def idf_get_demandmixername(self, chiller:Chiller, group:SourceGroup|None=None, index:int=0) -> str:
        return f"{self.idf_get_loopname(chiller, group, index)} Demand Mixer"

    def idf_get_supplybranchlistname(self, chiller:Chiller, group:SourceGroup|None=None, index:int=0) -> str:
        return f"{self.idf_get_loopname(chiller, group, index)} Supply BranchList"

    def idf_get_supplysplittername(self, chiller:Chiller, group:SourceGroup|None=None, index:int=0) -> str:
        return f"{self.idf_get_loopname(chiller, group, index)} Supply Splitter"

    def idf_get_supplymixername(self, chiller:Chiller, group:SourceGroup|None=None, index:int=0) -> str:
        return f"{self.idf_get_loopname(chiller, group, index)} Supply Mixer"
    
    def idf_get_design_spray_water_flow_rate(self, chiller:Chiller) -> float:

        # E+ 26.2 EvaporativeFluidCooler.idf: 0.002208 m3/s at 87921 W heat rejection.
        # https://github.com/NatLabRockies/EnergyPlus/blob/v26.2.0/testfiles/EvaporativeFluidCooler.idf
        # Spray flow affects drift/makeup water, not the heat transfer or fan power.
        capacity = self.capacity
        if capacity is None and chiller.capacity is not None:
            capacity = chiller.capacity * (1 + 1 / chiller.cop)
        if capacity is None:
            capacity = 87921
        return capacity * 0.002208 / 87921
    
    @property
    @abstractmethod
    def idf_objtypename(self) -> str: ...
    
    @abstractmethod
    def to_idf_main_object(self, chiller:Chiller, group:SourceGroup|None=None, index:int=0) -> list[IdfObject]:
        ...
    
    def to_idf_object(self, chiller:Chiller, group:SourceGroup|None=None, index:int=0) -> list[IdfObject]:
        
        component_obj = self.to_idf_main_object(chiller, group, index) + [
            IdfObject("Pump:VariableSpeed",{
                "Name": f"VSDPump_for_{self.idf_get_objname(chiller, group, index)}",
                # KICT/MOLIT (2014), Evaluation Method Standardization, pp.223–225.
                "End-Use Subcategory": "EPS_COOLING",
                "Inlet Node Name" : f"VSDPump_for_{self.idf_get_objname(chiller, group, index)} Water InletNode" ,
                "Outlet Node Name": f"VSDPump_for_{self.idf_get_objname(chiller, group, index)} Water OutletNode",
                "Design Maximum Flow Rate": "autosize",
                "Motor Efficiency": self.pump_efficiency,
                "Design Power Consumption": "autosize",
                "Pump Control Type": "Intermittent",
            }, ignore_default=False),
        ]
        
        non_functional_pipes = [
            # supply
            IdfObject("Pipe:Adiabatic",{
                "Name": f"{self.idf_get_loopname(chiller, group, index)} Supply Outlet Pipe",
                "Inlet Node Name": f"{self.idf_get_loopname(chiller, group, index)} Supply Outlet Pipe InletNode",
                "Outlet Node Name": f"{self.idf_get_loopname(chiller, group, index)} Supply Outlet Pipe OutletNode",
            }, ignore_default=False),
            # demand
            IdfObject("Pipe:Adiabatic",{
                "Name": f"{self.idf_get_loopname(chiller, group, index)} Demand Inlet Pipe",
                "Inlet Node Name": f"{self.idf_get_loopname(chiller, group, index)} Demand Inlet Pipe InletNode",
                "Outlet Node Name": f"{self.idf_get_loopname(chiller, group, index)} Demand Inlet Pipe OutletNode",
            }, ignore_default=False),
            IdfObject("Pipe:Adiabatic",{
                "Name": f"{self.idf_get_loopname(chiller, group, index)} Demand Bypass Pipe",
                "Inlet Node Name": f"{self.idf_get_loopname(chiller, group, index)} Demand Bypass Pipe InletNode",
                "Outlet Node Name": f"{self.idf_get_loopname(chiller, group, index)} Demand Bypass Pipe OutletNode",
            }, ignore_default=False),
            IdfObject("Pipe:Adiabatic",{
                "Name": f"{self.idf_get_loopname(chiller, group, index)} Demand Outlet Pipe",
                "Inlet Node Name": f"{self.idf_get_loopname(chiller, group, index)} Demand Outlet Pipe InletNode",
                "Outlet Node Name": f"{self.idf_get_loopname(chiller, group, index)} Demand Outlet Pipe OutletNode",
            }, ignore_default=False),
        ]
        
        branches = [
            # supply
            IdfObject("Branch",{
                "Name": f"{self.idf_get_loopname(chiller, group, index)} Supply Inlet",
                "Component 1 Object Type": "Pump:VariableSpeed",
                "Component 1 Name": f"VSDPump_for_{self.idf_get_objname(chiller, group, index)}",
                "Component 1 Inlet Node Name" : f"VSDPump_for_{self.idf_get_objname(chiller, group, index)} Water InletNode" ,
                "Component 1 Outlet Node Name": f"VSDPump_for_{self.idf_get_objname(chiller, group, index)} Water OutletNode",
            }, ignore_default=False),
            IdfObject("Branch",{
                "Name": f"{self.idf_get_loopname(chiller, group, index)} Supply MainComponent",
                "Component 1 Object Type": self.idf_objtypename,
                "Component 1 Name": self.idf_get_objname(chiller, group, index),
                "Component 1 Inlet Node Name" : f"{self.idf_get_objname(chiller, group, index)} Water InletNode" ,
                "Component 1 Outlet Node Name": f"{self.idf_get_objname(chiller, group, index)} Water OutletNode",
            }, ignore_default=False),
            IdfObject("Branch",{
                "Name": f"{self.idf_get_loopname(chiller, group, index)} Supply Outlet",
                "Component 1 Object Type": "Pipe:Adiabatic",
                "Component 1 Name": f"{self.idf_get_loopname(chiller, group, index)} Supply Outlet Pipe",
                "Component 1 Inlet Node Name" : f"{self.idf_get_loopname(chiller, group, index)} Supply Outlet Pipe InletNode" ,
                "Component 1 Outlet Node Name": f"{self.idf_get_loopname(chiller, group, index)} Supply Outlet Pipe OutletNode",
            }, ignore_default=False),
            # supply: list
            IdfObject("BranchList", {
               "Name": self.idf_get_supplybranchlistname(chiller, group, index),
               "Branch 1 Name": f"{self.idf_get_loopname(chiller, group, index)} Supply Inlet",
               "Branch 2 Name": f"{self.idf_get_loopname(chiller, group, index)} Supply MainComponent",
               "Branch 3 Name": f"{self.idf_get_loopname(chiller, group, index)} Supply Outlet",
            }, ignore_default=False),
            # demand
            IdfObject("Branch",{
                "Name": f"{self.idf_get_loopname(chiller, group, index)} Demand Inlet",
                "Component 1 Object Type": "Pipe:Adiabatic",
                "Component 1 Name": f"{self.idf_get_loopname(chiller, group, index)} Demand Inlet Pipe",
                "Component 1 Inlet Node Name" : f"{self.idf_get_loopname(chiller, group, index)} Demand Inlet Pipe InletNode" ,
                "Component 1 Outlet Node Name": f"{self.idf_get_loopname(chiller, group, index)} Demand Inlet Pipe OutletNode",
            }, ignore_default=False),
            IdfObject("Branch",{
                "Name": f"{self.idf_get_loopname(chiller, group, index)} Demand Bypass",
                "Component 1 Object Type": "Pipe:Adiabatic",
                "Component 1 Name": f"{self.idf_get_loopname(chiller, group, index)} Demand Bypass Pipe",
                "Component 1 Inlet Node Name" : f"{self.idf_get_loopname(chiller, group, index)} Demand Bypass Pipe InletNode" ,
                "Component 1 Outlet Node Name": f"{self.idf_get_loopname(chiller, group, index)} Demand Bypass Pipe OutletNode",
            }, ignore_default=False),
            IdfObject("Branch",{
                "Name": f"{self.idf_get_loopname(chiller, group, index)} Demand MainChiller",
                "Component 1 Object Type": chiller.idf_objtypename,
                "Component 1 Name": chiller.idf_get_objname(group, index),
                "Component 1 Inlet Node Name" : f"{chiller.idf_get_objname(group, index)} Condenser InletNode",
                "Component 1 Outlet Node Name": f"{chiller.idf_get_objname(group, index)} Condenser OutletNode",
            }, ignore_default=False),
            IdfObject("Branch",{
                "Name": f"{self.idf_get_loopname(chiller, group, index)} Demand Outlet",
                "Component 1 Object Type": "Pipe:Adiabatic",
                "Component 1 Name": f"{self.idf_get_loopname(chiller, group, index)} Demand Outlet Pipe",
                "Component 1 Inlet Node Name" : f"{self.idf_get_loopname(chiller, group, index)} Demand Outlet Pipe InletNode" ,
                "Component 1 Outlet Node Name": f"{self.idf_get_loopname(chiller, group, index)} Demand Outlet Pipe OutletNode",
            }, ignore_default=False),
            # demand: list
            IdfObject("BranchList", {
               "Name": self.idf_get_demandbranchlistname(chiller, group, index),
               "Branch 1 Name": f"{self.idf_get_loopname(chiller, group, index)} Demand Inlet",
               "Branch 2 Name": f"{self.idf_get_loopname(chiller, group, index)} Demand Bypass",
               "Branch 3 Name": f"{self.idf_get_loopname(chiller, group, index)} Demand MainChiller",
               "Branch 4 Name": f"{self.idf_get_loopname(chiller, group, index)} Demand Outlet",
            }, ignore_default=False),
        ]
        
        connectors = [
            # supply
            IdfObject("Connector:Splitter", {
                "Name": self.idf_get_supplysplittername(chiller, group, index),
                "Inlet Branch Name": f"{self.idf_get_loopname(chiller, group, index)} Supply Inlet",
                "Outlet Branch 1 Name": f"{self.idf_get_loopname(chiller, group, index)} Supply MainComponent",
            }, ignore_default=False),
            IdfObject("Connector:Mixer", {
                "Name": self.idf_get_supplymixername(chiller, group, index),
                "Outlet Branch Name": f"{self.idf_get_loopname(chiller, group, index)} Supply Outlet",
                "Inlet Branch 1 Name": f"{self.idf_get_loopname(chiller, group, index)} Supply MainComponent",
            }, ignore_default=False),
            IdfObject("ConnectorList",{
                "Name": f"{self.idf_get_loopname(chiller, group, index)} Supply Connectors",
                "Connector 1 Object Type": "Connector:Splitter",
                "Connector 1 Name"       : self.idf_get_supplysplittername(chiller, group, index),
                "Connector 2 Object Type": "Connector:Mixer",
                "Connector 2 Name"       : self.idf_get_supplymixername(chiller, group, index),
            }, ignore_default=False),
            # demand
            IdfObject("Connector:Splitter", {
                "Name": self.idf_get_demandsplittername(chiller, group, index),
                "Inlet Branch Name": f"{self.idf_get_loopname(chiller, group, index)} Demand Inlet",
                "Outlet Branch 1 Name": f"{self.idf_get_loopname(chiller, group, index)} Demand Bypass",
                "Outlet Branch 2 Name": f"{self.idf_get_loopname(chiller, group, index)} Demand MainChiller",
            }, ignore_default=False),
            IdfObject("Connector:Mixer", {
                "Name": self.idf_get_demandmixername(chiller, group, index),
                "Outlet Branch Name": f"{self.idf_get_loopname(chiller, group, index)} Demand Outlet",
                "Inlet Branch 1 Name": f"{self.idf_get_loopname(chiller, group, index)} Demand Bypass",
                "Inlet Branch 2 Name": f"{self.idf_get_loopname(chiller, group, index)} Demand MainChiller",
            }, ignore_default=False),
            IdfObject("ConnectorList",{
                "Name": f"{self.idf_get_loopname(chiller, group, index)} Demand Connectors",
                "Connector 1 Object Type": "Connector:Splitter",
                "Connector 1 Name"       : self.idf_get_demandsplittername(chiller, group, index),
                "Connector 2 Object Type": "Connector:Mixer",
                "Connector 2 Name"       : self.idf_get_demandmixername(chiller, group, index),
            }, ignore_default=False),
        ]
        
        loop_controls = [
            # load distribution
            IdfObject("CondenserEquipmentList", {
                "Name": f"{self.idf_get_loopname(chiller, group, index)} EquipmentList",
                "Equipment 1 Object Type": self.idf_objtypename,
                "Equipment 1 Name": self.idf_get_objname(chiller, group, index),
            }, ignore_default=False),
            IdfObject("PlantEquipmentOperation:CoolingLoad", {
                "Name": f"{self.idf_get_loopname(chiller, group, index)} Operation",
                "Load Range 1 Lower Limit":    0,
                "Load Range 1 Upper Limit": 1E20,
                "Range 1 Equipment List Name": f"{self.idf_get_loopname(chiller, group, index)} EquipmentList",
            }, ignore_default=False),
            IdfObject("CondenserEquipmentOperationSchemes", {
                "Name": f"{self.idf_get_loopname(chiller, group, index)} OperationScheme",
                "Control Scheme 1 Object Type": "PlantEquipmentOperation:CoolingLoad",
                "Control Scheme 1 Name": f"{self.idf_get_loopname(chiller, group, index)} Operation",
                "Control Scheme 1 Schedule Name": "ALLON"
            }, ignore_default=False),
            # setpoint
            IdfObject("SetpointManager:FollowOutdoorAirTemperature", {
                "Name":  f"{self.idf_get_loopname(chiller, group, index)} SetpointManager",
                # KDS 31 25 10:2026, Table 4.2-1
                # https://www.kcsc.re.kr/standardCode/viewer/KDS%2031%2025%2010%3A2026-02-23
                "Reference Temperature Type": "OutdoorAirWetBulb",
                "Offset Temperature Difference": 1.5,
                "Maximum Setpoint Temperature": 50,
                "Minimum Setpoint Temperature": 20,
                "Setpoint Node or NodeList Name": f"{self.idf_get_loopname(chiller, group, index)} Supply Outlet Pipe OutletNode",     
            }, ignore_default=False),
        ]
        
        loop = [
            IdfObject("CondenserLoop", {
                "Name": self.idf_get_loopname(chiller, group, index),
                "Condenser Equipment Operation Scheme Name": f"{self.idf_get_loopname(chiller, group, index)} OperationScheme",
                "Condenser Loop Temperature Setpoint Node Name": f"{self.idf_get_loopname(chiller, group, index)} Supply Outlet Pipe OutletNode",
                "Maximum Loop Temperature": 50,
                "Minimum Loop Temperature":  5,
                "Maximum Loop Flow Rate":"autosize",
                "Minimum Loop Flow Rate": 0,
                "Condenser Side Inlet Node Name" : f"VSDPump_for_{self.idf_get_objname(chiller, group, index)} Water InletNode",
                "Condenser Side Outlet Node Name": f"{self.idf_get_loopname(chiller, group, index)} Supply Outlet Pipe OutletNode",
                "Condenser Side Branch List Name": self.idf_get_supplybranchlistname(chiller, group, index),
                "Condenser Side Connector List Name": f"{self.idf_get_loopname(chiller, group, index)} Supply Connectors",
                "Demand Side Inlet Node Name" : f"{self.idf_get_loopname(chiller, group, index)} Demand Inlet Pipe InletNode",
                "Demand Side Outlet Node Name": f"{self.idf_get_loopname(chiller, group, index)} Demand Outlet Pipe OutletNode",
                "Condenser Demand Side Branch List Name": self.idf_get_demandbranchlistname(chiller, group, index),
                "Condenser Demand Side Connector List Name": f"{self.idf_get_loopname(chiller, group, index)} Demand Connectors",
            }, ignore_default=False),
            IdfObject("Sizing:Plant",{
                "Plant or Condenser Loop Name": self.idf_get_loopname(chiller, group, index),
                "Loop Type": "Condenser",
                "Design Loop Exit Temperature": 29,
                "Loop Design Temperature Difference": 5,
            })
        ]
        
        return component_obj + non_functional_pipes + branches + connectors + loop_controls + loop
    

class OpenSingleSpeedCoolingTower(CoolingTower):
    
    @property
    def idf_objtypename(self) -> str: 
        return "CoolingTower:SingleSpeed"
    
    def to_idf_main_object(self, chiller:Chiller, group:SourceGroup|None=None, index:int=0) -> list[IdfObject]: 

        return [
            IdfObject(self.idf_objtypename, {
                "Name": self.idf_get_objname(chiller, group, index),
                "Water Inlet Node Name": f"{self.idf_get_objname(chiller, group, index)} Water InletNode",
                "Water Outlet Node Name": f"{self.idf_get_objname(chiller, group, index)} Water OutletNode",
                "Design Water Flow Rate"          : "autosize",
                "Design Air Flow Rate"            : "autosize",
                "Design Fan Power"                : "autosize",
                "Design U-Factor Times Area Value": "autosize",
                "Free Convection Regime Air FLow Rate"            : "autocalculate",
                "Free Convection Regime U-Factor Times Area Value": "autocalculate",
                "Nominal Capacity": self.capacity if self.capacity is not None else (chiller.capacity if chiller.capacity is not None else 1E6),
                "Free Convection Capacity": "autocalculate",
                "Blowdown Makeup Water Usage Schedule Name": "ALLON"
            }, ignore_default=False)
        ]
        
class OpenTwoSpeedCoolingTower(CoolingTower):
    
    @property
    def idf_objtypename(self) -> str: 
        return "CoolingTower:TwoSpeed"
    
    def to_idf_main_object(self, chiller:Chiller, group:SourceGroup|None=None, index:int=0) -> list[IdfObject]: 

        return [
            IdfObject(self.idf_objtypename, {
                "Name": self.idf_get_objname(chiller, group, index),
                "Water Inlet Node Name": f"{self.idf_get_objname(chiller, group, index)} Water InletNode",
                "Water Outlet Node Name": f"{self.idf_get_objname(chiller, group, index)} Water OutletNode",
                "Design Water Flow Rate"          : "autosize",
                "High Fan Speed Air Flow Rate"            : "autosize",
                "High Fan Speed Fan Power"                : "autosize",
                "High Fan Speed U-Factor Times Area Value": "autosize",
                "Low Fan Speed Air Flow Rate"            : "autocalculate",
                "Low Fan Speed Fan Power"                : "autocalculate",
                "Low Fan Speed U-Factor Times Area Value": "autocalculate",
                "Free Convection Regime Air FLow Rate"            : "autocalculate",
                "Free Convection Regime U-Factor Times Area Value": "autocalculate",
                "High Speed Nominal Capacity": self.capacity if self.capacity is not None else (chiller.capacity if chiller.capacity is not None else 1E6),
                "Low Speed Nominal Capacity": "autocalculate",
                "Free Convection Nominal Capacity": "autocalculate",
                "Blowdown Makeup Water Usage Schedule Name": "ALLON"
            }, ignore_default=False)
        ]
        
        
class ClosedSingleSpeedCoolingTower(CoolingTower):

    @property
    def idf_objtypename(self) -> str:
        # KCS 31 25 10:2026, 2.2.3 (closed-circuit spray cooling).
        # https://www.kcsc.re.kr/standardCode/viewer/KCS%2031%2025%2010%3A2026-02-23
        return "EvaporativeFluidCooler:SingleSpeed"

    def to_idf_main_object(self, chiller:Chiller, group:SourceGroup|None=None, index:int=0) -> list[IdfObject]:

        return [
            IdfObject(self.idf_objtypename, {
                "Name": self.idf_get_objname(chiller, group, index),
                "Water Inlet Node Name": f"{self.idf_get_objname(chiller, group, index)} Water InletNode",
                "Water Outlet Node Name": f"{self.idf_get_objname(chiller, group, index)} Water OutletNode",
                "Design Spray Water Flow Rate": self.idf_get_design_spray_water_flow_rate(chiller),
                "Performance Input Method": "UFactorTimesAreaAndDesignWaterFlowRate",
                "Design Air Flow Rate U-Factor Times Area Value": "autosize",
                "Design Water Flow Rate"          : "autosize",
                "Design Air Flow Rate"            : "autosize",
                "Design Air Flow Rate Fan Power"  : "autosize",
                # EP 26.2 EvaporativeFluidCoolers.cc, CalculateWaterUsage().
                # https://github.com/NatLabRockies/EnergyPlus/blob/v26.2.0/src/EnergyPlus/EvaporativeFluidCoolers.cc#L2575-L2641
                "Evaporation Loss Mode": "LossFactor",
            })
        ]


class ClosedTwoSpeedCoolingTower(CoolingTower):

    @property
    def idf_objtypename(self) -> str:
        # KCS 31 25 10:2026, 2.2.3 (closed-circuit spray cooling).
        # https://www.kcsc.re.kr/standardCode/viewer/KCS%2031%2025%2010%3A2026-02-23
        return "EvaporativeFluidCooler:TwoSpeed"

    def to_idf_main_object(self, chiller:Chiller, group:SourceGroup|None=None, index:int=0) -> list[IdfObject]:

        return [
            IdfObject(self.idf_objtypename, {
                "Name": self.idf_get_objname(chiller, group, index),
                "Water Inlet Node Name": f"{self.idf_get_objname(chiller, group, index)} Water InletNode",
                "Water Outlet Node Name": f"{self.idf_get_objname(chiller, group, index)} Water OutletNode",
                "Design Spray Water Flow Rate": self.idf_get_design_spray_water_flow_rate(chiller),
                "Performance Input Method": "UFactorTimesAreaAndDesignWaterFlowRate",
                "High Fan Speed U-Factor Times Area Value": "autosize",
                "Low Fan Speed U-Factor Times Area Value": "autocalculate",
                "Design Water Flow Rate"          : "autosize",
                "High Fan Speed Air Flow Rate"            : "autosize",
                "High Fan Speed Fan Power"                : "autosize",
                "Low Fan Speed Air Flow Rate"            : "autocalculate",
                "Low Fan Speed Fan Power"                : "autocalculate",
                # EP 26.2 EvaporativeFluidCoolers.cc, CalculateWaterUsage().
                # https://github.com/NatLabRockies/EnergyPlus/blob/v26.2.0/src/EnergyPlus/EvaporativeFluidCoolers.cc#L2575-L2641
                "Evaporation Loss Mode": "LossFactor",
            })
        ]


class DirectFiredAbsorptionChiller(SourceSystem):
    
    def __init__(self,
        name:str,
        cop         :int|float,
        capacity    :int|float,
        heatsource  :Boiler   ,
        coolingtower:CoolingTower,
        *,
        pump_efficiency:int|float=0.9,
        setpoint_temperature:int|float=6,
        ) -> None: 
        
        # user properties
        self.name = name
        
        # fundamental properties
        self.cop          = cop
        self.capacity     = capacity
        self.heatsource   = heatsource
        self.coolingtower = coolingtower
        
        # additional properties
        self.pump_efficiency = pump_efficiency
        self.setpoint_temperature = setpoint_temperature
    
    @property
    def idf_objtypename(self) -> str:
        return "ChillerHeater:Absorption:DirectFired"

    def to_idf_condenser_pump_control_object(self, group:SourceGroup, index:int) -> list[IdfObject]:

        # EnergyPlus 26.2 ChillerGasAbsorption.cc: initialize() can request
        # design condenser flow before calculateChiller() resolves zero load.
        # Keep native flow during the first HVAC iteration, then stop the
        # dedicated pump only when both the evaporator and source loop are idle.
        name = self.idf_get_objname(group, index)
        prefix = "AbsCondenser_" + "".join(
            character
            if character.isascii() and character.isalnum()
            else f"_{ord(character):x}_"
            for character in name
        )
        pump_name = f"VSDPump_for_{self.coolingtower.idf_get_objname(self, group, index)}"

        return [
            IdfObject("EnergyManagementSystem:Sensor", [
                f"{prefix}_Cooling", name, "Chiller Heater Evaporator Cooling Rate",
            ]),
            IdfObject("EnergyManagementSystem:Sensor", [
                f"{prefix}_Flow", f"{name} ChilledWater InletNode", "System Node Mass Flow Rate",
            ]),
            IdfObject("EnergyManagementSystem:Sensor", [
                f"{prefix}_LoopLoad", group.idf_loopname, "Plant Supply Side Cooling Demand Rate",
            ]),
            IdfObject("EnergyManagementSystem:Sensor", [
                f"{prefix}_LoopFlow", f"{group.idf_loopname} Supply Outlet Pipe OutletNode", "System Node Mass Flow Rate",
            ]),
            IdfObject("EnergyManagementSystem:Actuator", [
                f"{prefix}_Pump", pump_name, "Pump", "Pump Mass Flow Rate",
            ]),
            IdfObject("EnergyManagementSystem:GlobalVariable", [f"{prefix}_Iteration"]),
            IdfObject("EnergyManagementSystem:Program", [
                f"{prefix}_Reset",
                f"SET {prefix}_Iteration = 0",
                f"SET {prefix}_Pump = Null",
            ]),
            IdfObject("EnergyManagementSystem:ProgramCallingManager", [
                f"{prefix}_ResetManager", "AfterPredictorAfterHVACManagers", f"{prefix}_Reset",
            ]),
            IdfObject("EnergyManagementSystem:Program", [
                f"{prefix}_Control",
                f"SET {prefix}_Iteration = {prefix}_Iteration + 1",
                f"SET {prefix}_Pump = Null",
                f"IF (WarmupFlag == 0) && ({prefix}_Iteration > 1)",
                f"  IF ({prefix}_Cooling <= 1) && ({prefix}_Flow <= 0.000001)",
                f"    IF ({prefix}_LoopLoad <= 1) && ({prefix}_LoopFlow <= 0.000001)",
                f"      SET {prefix}_Pump = 0",
                "    ENDIF",
                "  ENDIF",
                "ENDIF",
            ]),
            IdfObject("EnergyManagementSystem:ProgramCallingManager", [
                f"{prefix}_ControlManager", "InsideHVACSystemIterationLoop", f"{prefix}_Control",
            ]),
        ]

    def to_idf_main_object(self, group:SourceGroup, index:int) -> list[IdfObject]:

        NONUSED_HOTWATER_FLOWRATE = 1E-4

        curve_obj = [
            IdfObject("Curve:Biquadratic", [
                f"Curve_for_{self.idf_get_objname(group, index)}:ConstantTemperature",
                1, 0, 0, 0, 0, 0,
                0, 100, 0, 100,
                None, None, "Temperature", "Temperature", "Dimensionless",
            ]),
            IdfObject("Curve:Quadratic", [
                f"Curve_for_{self.idf_get_objname(group, index)}:CoolingFuelPLR",
                0.03303, 0.6852, 0.2818,
                0, 1,
                None, None, "Dimensionless", "Dimensionless",
            ]),
            IdfObject("Curve:Quadratic", [
                f"Curve_for_{self.idf_get_objname(group, index)}:ConstantPLR",
                1, 0, 0,
                0, 1,
                None, None, "Dimensionless", "Dimensionless",
            ]),
        ]

        component_obj = [
            IdfObject(self.idf_objtypename, {
                "Name": self.idf_get_objname(group, index),
                "Sizing Factor": group.sizing_factor(index),
                "Nominal Cooling Capacity": self.capacity if self.capacity is not None else "autosize",
                "Heating to Cooling Capacity Ratio": 0,
                "Fuel Input to Cooling Output Ratio": 1 / self.cop,
                "Fuel Input to Heating Output Ratio": 1 / self.heatsource.efficiency,
                "Electric Input to Cooling Output Ratio": 0.0045,
                "Electric Input to Heating Output Ratio": 0,
                "Chilled Water Inlet Node Name": f"{self.idf_get_objname(group, index)} ChilledWater InletNode",
                "Chilled Water Outlet Node Name": f"{self.idf_get_objname(group, index)} ChilledWater OutletNode",
                "Condenser Inlet Node Name": f"{self.idf_get_objname(group, index)} Condenser InletNode",
                "Condenser Outlet Node Name": f"{self.idf_get_objname(group, index)} Condenser OutletNode",
                "Hot Water Inlet Node Name": f"{self.idf_get_objname(group, index)} NonUsedHotWater InletNode",
                "Hot Water Outlet Node Name": f"{self.idf_get_objname(group, index)} NonUsedHotWater OutletNode",
                "Minimum Part Load Ratio": 0.15,
                "Maximum Part Load Ratio": 1,
                "Optimum Part Load Ratio": 0.65,
                "Design Entering Condenser Water Temperature": 35,
                "Design Leaving Chilled Water Temperature": group.setpoint_temperature,
                "Design Chilled Water Flow Rate": "autosize",
                "Design Condenser Water Flow Rate": "autosize",
                "Design Hot Water Flow Rate": NONUSED_HOTWATER_FLOWRATE,
                "Cooling Capacity Function of Temperature Curve Name":
                    f"Curve_for_{self.idf_get_objname(group, index)}:ConstantTemperature",
                "Fuel Input to Cooling Output Ratio Function of Temperature Curve Name":
                    f"Curve_for_{self.idf_get_objname(group, index)}:ConstantTemperature",
                "Fuel Input to Cooling Output Ratio Function of Part Load Ratio Curve Name":
                    f"Curve_for_{self.idf_get_objname(group, index)}:CoolingFuelPLR",
                "Electric Input to Cooling Output Ratio Function of Temperature Curve Name":
                    f"Curve_for_{self.idf_get_objname(group, index)}:ConstantTemperature",
                "Electric Input to Cooling Output Ratio Function of Part Load Ratio Curve Name":
                    f"Curve_for_{self.idf_get_objname(group, index)}:ConstantPLR",
                "Heating Capacity Function of Cooling Capacity Curve Name":
                    f"Curve_for_{self.idf_get_objname(group, index)}:ConstantPLR",
                "Fuel Input to Heat Output Ratio During Heating Only Operation Curve Name":
                    f"Curve_for_{self.idf_get_objname(group, index)}:ConstantPLR",
                "Temperature Curve Input Variable": "EnteringCondenser",
                "Condenser Type": "WaterCooled",
                "Chilled Water Temperature Lower Limit": 5,
                "Fuel Type": Fuel(self.heatsource.fuel).value,
            }),
        ]

        # Reuse the existing loop generator, then remove the boiler component.
        nonusedsource = Boiler(
            f"NonUsedHeating_for_{self.idf_get_objname(group, index)}",
            Fuel(self.heatsource.fuel),
            1,
            1,
        )
        nonusedloop_obj = [
            obj for obj in nonusedsource.to_idf_object()
            if obj.idd.name != "Boiler:HotWater"
        ]

        for obj in nonusedloop_obj:

            if (
                obj.idd.name == "Branch"
                and obj["Name"] == f"{nonusedsource.idf_loopname} Supply MainComponent"
            ):
                obj["Component 1 Object Type"] = self.idf_objtypename
                obj["Component 1 Name"] = self.idf_get_objname(group, index)
                obj["Component 1 Inlet Node Name"] = f"{self.idf_get_objname(group, index)} NonUsedHotWater InletNode"
                obj["Component 1 Outlet Node Name"] = f"{self.idf_get_objname(group, index)} NonUsedHotWater OutletNode"

            elif obj.idd.name == "PlantEquipmentList":
                obj["Equipment 1 Object Type"] = self.idf_objtypename
                obj["Equipment 1 Name"] = self.idf_get_objname(group, index)

            elif obj.idd.name == "Pump:VariableSpeed":
                obj["Design Maximum Flow Rate"] = NONUSED_HOTWATER_FLOWRATE
                obj["Design Minimum Flow Rate"] = 0
                obj["Design Pump Head"] = 0
                obj["Design Power Consumption"] = 0
                obj["Pump Control Type"] = "Intermittent"
                obj["Pump Flow Rate Schedule Name"] = "ALLOFF"

            elif obj.idd.name == "PlantLoop":
                obj["Maximum Loop Flow Rate"] = NONUSED_HOTWATER_FLOWRATE
                obj["Minimum Loop Flow Rate"] = 0

            elif obj.idd.name == "PlantEquipmentOperationSchemes":
                obj["Control Scheme 1 Schedule Name"] = "ALLOFF"

            elif obj.idd.name == "AvailabilityManager:Scheduled":
                obj["Schedule Name"] = "ALLOFF"

        # The direct-fired model checks setpoints at both component outlets.
        control_obj = [
            IdfObject("SetpointManager:Scheduled", {
                "Name": f"{self.idf_get_objname(group, index)} ChilledWater SetpointManager",
                "Control Variable": "Temperature",
                "Schedule Name": f"{group.idf_loopname} SetpointTemperature",
                "Setpoint Node or NodeList Name": f"{self.idf_get_objname(group, index)} ChilledWater OutletNode",
            }),
            IdfObject("SetpointManager:Scheduled", {
                "Name": f"{self.idf_get_objname(group, index)} NonUsedHotWater SetpointManager",
                "Control Variable": "Temperature",
                "Schedule Name": f"{nonusedsource.idf_loopname} SetpointTemperature",
                "Setpoint Node or NodeList Name": f"{self.idf_get_objname(group, index)} NonUsedHotWater OutletNode",
            }),
        ]

        subloop_obj = nonusedloop_obj + self.coolingtower.to_idf_object(self, group, index)

        return (curve_obj + component_obj + control_obj + subloop_obj
                + self.to_idf_condenser_pump_control_object(group, index))
        

class HotWaterAbsorptionChiller(DirectFiredAbsorptionChiller):

    def __init__(self,
        name:str,
        cop         :int|float,
        capacity    :int|float|None,
        heatsource  :Boiler|DistrictHeating,
        coolingtower:CoolingTower,
        *,
        pump_efficiency:int|float=0.9,
        setpoint_temperature:int|float=6,
        ) -> None:

        # user properties
        self.name = name

        # fundamental properties
        self.cop          = cop
        self.capacity     = capacity
        self.heatsource   = heatsource
        self.coolingtower = coolingtower

        # additional properties
        self.pump_efficiency = pump_efficiency
        self.setpoint_temperature = setpoint_temperature

    @property
    def idf_objtypename(self) -> str:
        return "Chiller:Absorption:Indirect"

    def to_idf_main_object(self, group:SourceGroup, index:int) -> list[IdfObject]:

        # The indirect model applies cycling once, to the full-load heat input
        # ratio multiplied by nominal capacity (EnergyPlus 26.2 ChillerIndirectAbsorption.cc).
        name = self.idf_get_objname(group, index)
        curve_obj = [
            IdfObject("Curve:Quadratic", [
                f"Curve_for_{name}:GeneratorHeatInputPLR",
                0.03303 / self.cop, 0.6852 / self.cop, 0.2818 / self.cop,
                0, 1,
                None, None, "Dimensionless", "Dimensionless",
            ]),
            IdfObject("Curve:Quadratic", [
                f"Curve_for_{name}:PumpElectricInputPLR",
                1, 0, 0,
                0, 1,
                None, None, "Dimensionless", "Dimensionless",
            ]),
        ]

        component_obj = [
            IdfObject(self.idf_objtypename, {
                "Name": self.idf_get_objname(group, index),
                "Sizing Factor": group.sizing_factor(index),
                "Nominal Capacity": self.capacity if self.capacity is not None else "autosize",
                "Nominal Pumping Power": "autosize",
                "Chilled Water Inlet Node Name" : f"{self.idf_get_objname(group, index)} ChilledWater InletNode" ,
                "Chilled Water Outlet Node Name": f"{self.idf_get_objname(group, index)} ChilledWater OutletNode",
                "Condenser Inlet Node Name" : f"{self.idf_get_objname(group, index)} Condenser InletNode" ,
                "Condenser Outlet Node Name": f"{self.idf_get_objname(group, index)} Condenser OutletNode",
                "Minimum Part Load Ratio": 0.15,
                "Maximum Part Load Ratio": 1,
                "Optimum Part Load Ratio": 0.65,
                "Design Condenser Inlet Temperature": 35,
                "Design Chilled Water Flow Rate"  : "autosize",
                "Design Condenser Water Flow Rate": "autosize",
                "Generator Heat Input Function of Part Load Ratio Curve Name": f"Curve_for_{name}:GeneratorHeatInputPLR",
                "Pump Electric Input Function of Part Load Ratio Curve Name": f"Curve_for_{name}:PumpElectricInputPLR",
                "Chilled Water Outlet Temperature Lower Limit": 5,
                "Generator Inlet Node Name" : f"{self.idf_get_objname(group, index)} Generator InletNode",
                "Generator Outlet Node Name": f"{self.idf_get_objname(group, index)} Generator OutletNode",
                "Generator Heat Source Type": "HotWater",
                "Design Generator Fluid Flow Rate": "autosize",
            }),
        ]

        subloop_obj = self.to_idf_generator_object(group, index) + self.coolingtower.to_idf_object(self, group, index)

        return curve_obj+component_obj+subloop_obj

    def to_idf_generator_object(self,
        group:SourceGroup|None=None,
        index:int=0,
        ) -> list[IdfObject]:

        subloop = HotWaterSourceGroup(
            f"Generator_for_{self.idf_get_objname(group, index)}",
            [self.heatsource],
        )
        subloop_obj = subloop.to_idf_object()
        # KICT/MOLIT (2014), Evaluation Method Standardization, pp.223–225.
        # The generator loop serves absorption cooling, not space heating.
        for obj in subloop_obj:
            if obj.idd.name in ("Pump:VariableSpeed", "Pump:ConstantSpeed"):
                obj["End-Use Subcategory"] = "EPS_COOLING"

        generatorbranch_name = f"{subloop.idf_loopname} Demand MainGenerator"
        generatorbranch_obj = [
            IdfObject("Branch", {
                    "Name": generatorbranch_name,
                    "Component 1 Object Type": self.idf_objtypename,
                    "Component 1 Name": self.idf_get_objname(group, index),
                    "Component 1 Inlet Node Name" : f"{self.idf_get_objname(group, index)} Generator InletNode",
                    "Component 1 Outlet Node Name": f"{self.idf_get_objname(group, index)} Generator OutletNode",
                }),
        ]

        # splitter
        subloop_demandsplitter_obj = [obj for obj in subloop_obj if (obj.idd.name == "Connector:Splitter") and obj["Name"] == subloop.idf_demandsplittername][0]
        num_current_branches = DemandBranchAppender.count_current_branches_connector(subloop_demandsplitter_obj)
        subloop_demandsplitter_obj[f"Outlet Branch {num_current_branches+1} Name"] = generatorbranch_name

        # mixer
        subloop_demandmixer_obj = [obj for obj in subloop_obj if (obj.idd.name == "Connector:Mixer") and obj["Name"] == subloop.idf_demandmixername][0]
        num_current_branches = DemandBranchAppender.count_current_branches_connector(subloop_demandmixer_obj)
        subloop_demandmixer_obj[f"Inlet Branch {num_current_branches+1} Name"] = generatorbranch_name

        # branchlist
        subloop_demandbranchlist_obj = [obj for obj in subloop_obj if (obj.idd.name == "BranchList") and obj["Name"] == subloop.idf_demandbranchlistname][0]
        num_current_branches = DemandBranchAppender.count_current_branches_branchlist(subloop_demandbranchlist_obj)
        lastbranch = subloop_demandbranchlist_obj[f"Branch {num_current_branches} Name"]
        subloop_demandbranchlist_obj[f"Branch {num_current_branches} Name"] = generatorbranch_name
        subloop_demandbranchlist_obj[f"Branch {num_current_branches+1} Name"] = lastbranch

        return subloop_obj + generatorbranch_obj


class Boiler(SourceSystem):
    
    def __init__(self,
        name:str,
        fuel      :Fuel,
        efficiency:int|float,
        capacity  :int|float|None=None,
        *,
        pump_efficiency     :int|float = 0.9,
        setpoint_temperature:int|float = 60
        ) -> None:
        
        self.name = name
        self.fuel = fuel
        self.efficiency = efficiency
        self.capacity   = capacity
        
        self.pump_efficiency = pump_efficiency
        self.setpoint_temperature = setpoint_temperature
    
    """ idf-related
    """
    
    @property
    def idf_objtypename(self) -> str:
        return "Boiler:HotWater"
        
    def to_idf_main_object(self, group:SourceGroup, index:int) -> list[IdfObject]:

        components = [
            IdfObject("Boiler:HotWater",{
                "Name": self.idf_get_objname(group, index),
                "Sizing Factor": group.sizing_factor(index),
                "Fuel Type": self.fuel.value,
                "Nominal Capacity": self.capacity if self.capacity is not None else "autosize",
                "Nominal Thermal Efficiency": self.efficiency,
                "Efficiency Curve Temperature Evaluation Variable": "LeavingBoiler",
                "Boiler Water Inlet Node Name" : f"{self.idf_get_objname(group, index)} Water InletNode" ,
                "Boiler Water Outlet Node Name": f"{self.idf_get_objname(group, index)} Water OutletNode",
            }, ignore_default=False),
        ]

        return components


class SolarThermalCollector(SourceSystem):

    pump_efficiency = 0.9

    def __init__(self,
        name:str,
        area      :int|float,
        tilt      :int|float,
        azimuth   :int|float, # deg, clockwise from north
        efficiency:int|float,
        ) -> None:

        self.name = name
        if any(isinstance(value, bool) or not math.isfinite(value) for value in (area, tilt, azimuth, efficiency)):
            raise ValueError("Collector properties must be finite numbers.")
        if area <= 0 or not 0 < efficiency <= 1 or not 0 <= tilt <= 90 or not 0 <= azimuth < 360:
            raise ValueError("Invalid collector area, efficiency, tilt or azimuth.")

        self.area       = area
        self.tilt       = tilt
        self.azimuth    = azimuth
        self.efficiency = efficiency

    """ idf-related
    """

    @property
    def idf_objtypename(self) -> str:
        return "PlantComponent:UserDefined"

    @property
    def idf_fluidname(self) -> str:
        return "Water"

    def to_idf_main_object(self,
        group:HotWaterSourceGroup,
        index:int,
        *,
        inlet_node_name:str|None=None,
        ) -> list[IdfObject]:

        # EnergyPlus 26.2 EMS Application Guide, User-Defined Plant Component.
        # See ExampleFiles/EMSUserDefined5ZoneAirCooled.idf for the connection actuators.
        name = self.idf_get_objname(group, index)
        prefix = "ST_" + group.name.encode().hex()
        inlet = inlet_node_name or self.idf_get_inletnodename(group, index)
        objects = [
            IdfObject(self.idf_objtypename, [
                name, None, 1, inlet, self.idf_get_outletnodename(group, index),
                "MeetsLoadWithPassiveCapacity", "ReceivesWhateverFlowAvailable",
                f"{prefix}_InitManager", f"{prefix}_Manager",
            ]),
            IdfObject("EnergyManagementSystem:InternalVariable", [
                f"{prefix}_Design", group.idf_loopname, "Plant Design Volume Flow Rate",
            ]),
        ]
        for key, field in (("Tin", "Temperature"), ("Flow", "Mass Flow Rate"), ("Cp", "Specific Heat")):
            objects.append(IdfObject("EnergyManagementSystem:InternalVariable", [
                f"{prefix}_{key}", name, f"Inlet {field} for Plant Connection 1",
            ]))
        for key, field in (("Tout", "Outlet Temperature"), ("MaxFlow", "Maximum Mass Flow Rate"),
                           ("MinFlow", "Minimum Mass Flow Rate"), ("Request", "Mass Flow Rate")):
            objects.append(IdfObject("EnergyManagementSystem:Actuator", [
                f"{prefix}_{key}", name, "Plant Connection 1", field,
            ]))

        # KS B 8295, gross area. Daily heat gain / irradiation at reference conditions.
        # Lee et al. (2024), sec. 3.2 and Table 1, doi:10.7836/kses.2024.44.5.011.
        lines = ["SET QAvailable = 0"]
        for i, (collector, count) in enumerate(Counter(group.collectors).items()):
            surface = f"Shading4Collector:{collector.name}"
            sensor = f"{prefix}_I{i}"
            side = math.sqrt(collector.area)
            objects += [
                IdfObject("Shading:Site", [surface, collector.azimuth, collector.tilt, 0,0,10, side,side]),
                IdfObject("EnergyManagementSystem:Sensor", [
                    sensor, surface, "Surface Outside Face Incident Solar Radiation Rate per Area",
                ]),
            ]
            area = collector.area * count
            lines.append(f"SET QAvailable = QAvailable + {sensor} * {area * collector.efficiency}")

        # The plant resolves actual flow. Never calculate heat from requested flow.
        # EPlusSimple: no storage. Heat the circulating water up to the loop setpoint.
        lines += [
            f"SET {prefix}_Request = {prefix}_MaxFlow",
            f"SET {prefix}_Tout = {prefix}_Tin",
            f"SET Cdot = {prefix}_Flow * {prefix}_Cp",
            f"SET DeltaT = @Max 0 ({group.setpoint_temperature} - {prefix}_Tin)",
            "SET QUsed = @Min QAvailable (Cdot * DeltaT)",
            "IF Cdot > 0",
            f"  SET {prefix}_Tout = {prefix}_Tin + QUsed / Cdot",
            "ENDIF",
            "SET EUsed = QUsed * SystemTimeStep * 3600",
            "SET EAvailable = QAvailable * SystemTimeStep * 3600",
        ]
        objects += [
            IdfObject("EnergyManagementSystem:Program", [
                f"{prefix}_Init",
                f"SET {prefix}_MinFlow = 0",
                f"SET {prefix}_MaxFlow = {prefix}_Design * 1000",
            ]),
            IdfObject("EnergyManagementSystem:ProgramCallingManager", [
                f"{prefix}_InitManager", "UserDefinedComponentModel", f"{prefix}_Init",
            ]),
            IdfObject("EnergyManagementSystem:Program", [f"{prefix}_Model", *lines]),
            IdfObject("EnergyManagementSystem:ProgramCallingManager", [
                f"{prefix}_Manager", "UserDefinedComponentModel", f"{prefix}_Model",
            ]),
        ]

        table = [f"EPS_SOLAR_{group.name}_MONTHLY", 6]
        for key, variable in (("AVAILABLE", "EAvailable"), ("USED", "EUsed")):
            meter = f"EPS_SOLAR_{group.name}_{key}"
            objects += [
                IdfObject("EnergyManagementSystem:OutputVariable", [
                    f"{meter} Energy", variable, "Summed", "SystemTimestep", f"{prefix}_Model", "J",
                ]),
                IdfObject("Meter:Custom", [meter, "Generic", "EMS", f"{meter} Energy"]),
            ]
            table.extend([meter, "SumOrAverage"])
        return objects + [IdfObject("Output:Table:Monthly", table)]


class SteamBoiler(SourceSystem):
    
    def __init__(self,
        name:str,
        fuel      :Fuel,
        efficiency:int|float,
        capacity  :int|float|None=None,
        *,
        pump_efficiency           :int|float = 0.9,
        setpoint_temperature      :int|float = 100,
        maximum_operating_pressure:int|float = 160000,
        degree_of_subcooling      :int|float = 5,
        ) -> None:
        
        self.name = name
        self.fuel = fuel
        self.efficiency = efficiency
        self.capacity   = capacity
        
        self.pump_efficiency = pump_efficiency
        self.setpoint_temperature = setpoint_temperature
        self.maximum_operating_pressure = maximum_operating_pressure
        self.degree_of_subcooling = degree_of_subcooling
    
    """ idf-related
    """
    
    @property
    def idf_objtypename(self) -> str:
        return "Boiler:Steam"
        
    def to_idf_main_object(self, group:SourceGroup, index:int) -> list[IdfObject]:

        components = [
            IdfObject("Boiler:Steam",{
                "Name": self.idf_get_objname(group, index),
                "Sizing Factor": group.sizing_factor(index),
                "Fuel Type": self.fuel.value,
                "Nominal Capacity": self.capacity if self.capacity is not None else "autosize",
                "Maximum Operating Pressure": self.maximum_operating_pressure,
                "Theoretical Efficiency": self.efficiency,
                "Design Outlet Steam Temperature": group.setpoint_temperature,
                "Minimum Part Load Ratio": 0.001,
                "Maximum Part Load Ratio": 1.0,
                "Optimum Part Load Ratio": 1.0,
                "Coefficient 1 of Fuel Use Function of Part Load Ratio Curve": 1.0,
                "Coefficient 2 of Fuel Use Function of Part Load Ratio Curve": 0.0,
                "Coefficient 3 of Fuel Use Function of Part Load Ratio Curve": 0.0,
                "Water Inlet Node Name"  : f"{self.idf_get_objname(group, index)} Steam InletNode" ,
                "Steam Outlet Node Name": f"{self.idf_get_objname(group, index)} Steam OutletNode",
            }, ignore_default=False),
        ]

        return components
    

class DistrictHeating(SourceSystem):
    
    SETPOINT_TEMPERATURE_DEFAULT = 70
    RETURN_TEMPERATURE_DEFAULT = 50
    
    def __init__(self,
        name:str,
        capacity:int|float|None = None,
        *,
        pump_efficiency:int|float = 0.9,
        ) -> None:
        
        self.name = name
        self.capacity = capacity
        self.pump_efficiency = pump_efficiency

    """ idf-related
    """
    
    @property
    def idf_objtypename(self) -> str:
        return "DistrictHeating:Water"
    
    def idf_get_inletnodename(self, group:SourceGroup|None=None, index:int=0) -> str:
        return f"{self.idf_get_objname(group, index)} Supply Outlet Pipe OutletNode"
    
    def idf_get_outletnodename(self, group:SourceGroup|None=None, index:int=0) -> str:
        return f"{self.idf_get_objname(group, index)} Demand Inlet Pipe InletNode"
    
    def to_idf_main_object(self, group:SourceGroup, index:int) -> list[IdfObject]:

        components = [
            IdfObject(self.idf_objtypename,{
                "Name": self.idf_get_objname(group, index),
                "Nominal Capacity": self.capacity if self.capacity is not None else "autosize",
                "Hot Water Inlet Node Name" : self.idf_get_inletnodename(group, index),
                "Hot Water Outlet Node Name": self.idf_get_outletnodename(group, index),
            }, ignore_default=False),
        ]

        return components

class DistrictCooling(SourceSystem):
    
    SETPOINT_TEMPERATURE_DEFAULT = 3
    
    def __init__(self,
        name:str,
        capacity:int|float|None = None,
        *,
        pump_efficiency:float = 0.9,
        ) -> None:
        
        self.name = name
        self.capacity = capacity
        self.pump_efficiency = pump_efficiency

    """ idf-related
    """
    
    @property
    def idf_objtypename(self) -> str:
        return "DistrictCooling"
    
    def to_idf_main_object(self, group:SourceGroup, index:int) -> list[IdfObject]:

        component_obj = [
            IdfObject(self.idf_objtypename,{
                "Name": self.idf_get_objname(group, index),
                "Nominal Capacity": self.capacity if self.capacity is not None else "autosize",
                "Chilled Water Inlet Node Name" : self.idf_get_inletnodename(group, index),
                "Chilled Water Outlet Node Name": self.idf_get_outletnodename(group, index),
            }, ignore_default=False),
        ]

        return component_obj

class HeatStorageSystem(ABC):

    @abstractmethod
    def to_idf_main_object(
        self,
        group:SourceGroup,
        index:int,
        ) -> list[IdfObject]: ...
    
    """ idf-related naming rules
    """
    
    @property
    def idf_objname(self) -> str:
        return f"{type(self).__name__}_named_{self.name}"
    
    def idf_get_objname(self, group:SourceGroup, index:int) -> str:
        return f"{self.idf_objname}_in_{group.name}_{index+1}"
    
    def idf_get_inletnodename(self, group:SourceGroup, index:int) -> str:
        return f"{self.idf_get_objname(group, index)} ChilledWater InletNode"
    
    def idf_get_outletnodename(self, group:SourceGroup, index:int) -> str:
        return f"{self.idf_get_objname(group, index)} ChilledWater OutletNode"
    
    @property
    @abstractmethod
    def idf_objtypename(self) -> str: ...

class IceStorage(HeatStorageSystem):
    
    def __init__(self,
        name    :str,
        capacity:int|float,
        ) -> None:
        
        # user properties
        self.name = name
        
        # fundamental properties
        self.capacity = capacity
    
    @property
    def capacity(self) -> int|float:
        return self.__capacity
    
    @capacity.setter
    @validate_range(min=math.nextafter(0, math.inf))
    @validate_type(int, float)
    def capacity(self, value:int|float) -> None:
        self.__capacity = value
    
    @property
    def idf_objtypename(self) -> str:
        return "ThermalStorage:Ice:Simple"
    
    def to_idf_main_object(self, group:SourceGroup, index:int, *, inlet_node_name:str|None=None) -> list[IdfObject]:

        return [
            IdfObject(self.idf_objtypename, {
                "Name": self.idf_get_objname(group, index),
                "Ice Storage Type": "IceOnCoilInternal",
                "Capacity": self.capacity * 0.0036,
                "Inlet Node Name" : self.idf_get_inletnodename(group, index) if inlet_node_name is None else inlet_node_name,
                "Outlet Node Name": self.idf_get_outletnodename(group, index),
            }, ignore_default=True),
        ]
        
class ChilledWaterStorage(HeatStorageSystem):
    
    def __init__(self,
        name  :str,
        volume:int|float,
        ) -> None:
        
        # user properties
        self.name = name
        
        # fundamental properties
        self.volume = volume
    
    @property
    def volume(self) -> int|float:
        return self.__volume
    
    @volume.setter
    @validate_range(min=math.nextafter(0, math.inf))
    @validate_type(int, float)
    def volume(self, value:int|float) -> None:
        self.__volume = value
    
    @property
    def idf_objtypename(self) -> str:
        return "ThermalStorage:ChilledWater:Mixed"
    
    def idf_get_sourceinletnodename(self, group:SourceGroup, index:int) -> str:
        return f"{self.idf_get_objname(group, index)} SourceWater InletNode"
    
    def idf_get_sourceoutletnodename(self, group:SourceGroup, index:int) -> str:
        return f"{self.idf_get_objname(group, index)} SourceWater OutletNode"
    
    def to_idf_main_object(
        self, group:SourceGroup, index:int, *, inlet_node_name:str|None=None
        ) -> list[IdfObject]:

        height = (16 * self.volume / math.pi) ** (1 / 3)
        diameter = height / 2
        surface_area = (
            math.pi * diameter * height
            + math.pi * diameter ** 2 / 2
        )
        nominal_cooling_capacity = (
            self.volume
            * THERMAL.WATER_DENSITY
            * THERMAL.WATER_SPECIFIC_HEAT
            * 4 / (10 * Unit.HOUR2SEC)
        )

        return [
            IdfObject(self.idf_objtypename, {
                "Name": self.idf_get_objname(group, index),
                "Tank Volume": self.volume,
                "Setpoint Temperature Schedule Name": f"{group.idf_loopname} StorageSetpointTemperature",
                "Deadband Temperature Difference": 1,
                "Minimum Temperature Limit": 1,
                "Nominal Cooling Capacity": nominal_cooling_capacity,
                "Ambient Temperature Indicator": "Schedule",
                "Ambient Temperature Schedule Name": f"{group.idf_loopname} StorageAmbientTemperature",
                "Heat Gain Coefficient from Ambient Temperature": 0.3 * surface_area,
                "Use Side Inlet Node Name": self.idf_get_inletnodename(group, index) if inlet_node_name is None else inlet_node_name,
                "Use Side Outlet Node Name": self.idf_get_outletnodename(group, index),
                "Use Side Availability Schedule Name": "ALLON",
                "Use Side Design Flow Rate": "autosize",
                "Source Side Inlet Node Name": self.idf_get_sourceinletnodename(group, index),
                "Source Side Outlet Node Name": self.idf_get_sourceoutletnodename(group, index),
                "Source Side Availability Schedule Name": f"{group.idf_loopname} StorageCharging",
                "Source Side Design Flow Rate": "autosize",
                "Tank Recovery Time": 10,
            }, ignore_default=True),
        ]

class SourceGroup:

    supported_sources = ()

    def __init__(self,
        name   :str,
        systems:list[SourceSystem],
        ) -> None:

        self.name = name
        self.systems = systems
        self._direct_source = None

    def sizing_factor(self, index:int) -> float:

        if len(self.systems) == 1:
            return 1
        capacities = [system.idf_get_capacity(self) for system in self.systems]
        if any(capacity is None for capacity in capacities):
            return 1 / len(self.systems)
        return capacities[index] / sum(capacities)

    """ idf-related naming rules
    """

    @property
    def idf_objname(self) -> str:
        if self._direct_source is not None:
            return self._direct_source.idf_objname
        return f"{type(self).__name__}_named_{self.name}"

    @property
    def idf_loopname(self) -> str:
        return f"Loop_for_{self.name}"

    @property
    def idf_demandbranchlistname(self) -> str:
        return f"{self.idf_loopname} Demand BranchList"

    @property
    def idf_demandsplittername(self) -> str:
        return f"{self.idf_loopname} Demand Splitter"

    @property
    def idf_demandmixername(self) -> str:
        return f"{self.idf_loopname} Demand Mixer"

    @property
    def idf_supplybranchlistname(self) -> str:
        return f"{self.idf_loopname} Supply BranchList"

    @property
    def idf_supplysplittername(self) -> str:
        return f"{self.idf_loopname} Supply Splitter"

    @property
    def idf_supplymixername(self) -> str:
        return f"{self.idf_loopname} Supply Mixer"

    
    def to_idf_object(self,
        *,
        storage_supply:tuple=(),
        storage_demand:tuple=(),
        storage_setpoint:int|float|None=None,
        dhw_design_flow:float|None=None,
        source_temperatures:dict|None=None,
        ) -> list[IdfObject]:

        ice_storage = isinstance(self, ChilledWaterSourceGroup) and any(isinstance(storage, IceStorage) for storage in self.storages)

        loop_flow    = "autosize" if dhw_design_flow is None else dhw_design_flow
        distribution = "SequentialLoad" if ice_storage else "UniformLoad"
        
        if isinstance(self, HotWaterSourceGroup):
            fluid_name = "Water"
            pipe_type = "Pipe:Adiabatic"
            operation_type = "PlantEquipmentOperation:HeatingLoad"
            sizing_type = "Heating"
            setpoint_temperature = self.setpoint_temperature
            temperature_difference = (
                DistrictHeating.SETPOINT_TEMPERATURE_DEFAULT
                - DistrictHeating.RETURN_TEMPERATURE_DEFAULT
                if all(isinstance(system, DistrictHeating) for system in self.systems)
                else 10
            )
            # WaterUse:Connections registers peak draw flow for plant sizing (EnergyPlus WaterUse.cc).
            if dhw_design_flow is not None:
                temperature_difference = setpoint_temperature - DomesticHotWater.COLD_TEMPERATURE
                # EnergyPlus Input Output Reference, PlantLoop, Load Distribution Scheme.
                # Equal part-load ratios avoid overloading small parallel DHW branches.
                if len(self.systems) > 1:
                    distribution = "UniformPLR"
            maximum_temperature = 99.9

        elif isinstance(self, SteamSourceGroup):
            fluid_name = "Steam"
            pipe_type = "Pipe:Adiabatic:Steam"
            operation_type = "PlantEquipmentOperation:HeatingLoad"
            sizing_type = "Steam"
            setpoint_temperature = self.setpoint_temperature
            temperature_difference = self.degree_of_subcooling
            maximum_temperature = setpoint_temperature + 10

        elif isinstance(self, ChilledWaterSourceGroup):
            fluid_name = "Water"
            pipe_type = "Pipe:Adiabatic"
            operation_type = "PlantEquipmentOperation:CoolingLoad"
            sizing_type = "Cooling"
            setpoint_temperature = self.setpoint_temperature
            temperature_difference = 4
            maximum_temperature = 80

        if storage_setpoint is not None:
            setpoint_temperature = storage_setpoint

        if isinstance(self, SteamSourceGroup):
            pump_type = "Pump:VariableSpeed:Condensate"
            pump_flow_field = "Design Steam Volume Flow Rate"
            pump_name = f"VSDPump_for_{self.idf_objname}"
        elif self.pump_type == "constant":
            pump_type = "Pump:ConstantSpeed"
            pump_flow_field = "Design Flow Rate"
            pump_name = f"ConstantPump_for_{self.idf_objname}"
        else:
            pump_type = "Pump:VariableSpeed"
            pump_flow_field = "Design Maximum Flow Rate"
            pump_name = f"VSDPump_for_{self.idf_objname}"

        setting_source = self._direct_source
        if setting_source is None and len(self.systems) == 1:
            setting_source = self.systems[0]
        pump_efficiency = 0.9 if setting_source is None else setting_source.pump_efficiency
        
        components = []
        if ice_storage:
            recirculation_name = f"{self.idf_loopname} IceChargeRecirculation"
            recirculation_inlet = f"{recirculation_name} InletNode"
            recirculation_outlet = f"{recirculation_name} OutletNode"
            # 40% glycol approximate volumetric heat capacity, 4 K charging
            # design temperature span, and the existing 10-hour charge window.
            charge_flow = sum(storage.capacity for storage in self.storages if isinstance(storage, IceStorage)) / 10 * 1000 / (3.8e6 * 4)
            storage_demand = (*storage_demand, ("LoadProfile:Plant", recirculation_name, recirculation_inlet, recirculation_outlet))
            components += [
                IdfObject("LoadProfile:Plant", {
                    "Name": recirculation_name,
                    "Inlet Node Name": recirculation_inlet,
                    "Outlet Node Name": recirculation_outlet,
                    "Load Schedule Name": "ALLOFF",
                    "Peak Flow Rate": charge_flow,
                    "Flow Rate Fraction Schedule Name": f"{recirculation_name} FlowFraction",
                    "Plant Loop Fluid Type": "Water",
                }),
                IdfObject("Schedule:Constant", {"Name": f"{recirculation_name} FlowFraction", "Hourly Value": 0}),
            ]

        for index, system in enumerate(self.systems):
            if isinstance(system, WaterSourceHeatPump):
                temperatures = (source_temperatures or {}).get(type(system))
                temperature = None if temperatures is None else temperatures[0 if isinstance(self, HotWaterSourceGroup) else 1]
                components += system.to_idf_main_object(self, index, source_temperature=temperature)
            else:
                components += system.to_idf_main_object(self, index)

        components += [
            IdfObject(pump_type,{
                "Name": pump_name,
                # KICT/MOLIT (2014), Evaluation Method Standardization, pp.156–158, 223–225.
                "End-Use Subcategory": "EPS_COOLING" if isinstance(self, ChilledWaterSourceGroup) else "EPS_HEATING",
                "Inlet Node Name" : f"{pump_name} {fluid_name} InletNode" ,
                "Outlet Node Name": f"{pump_name} {fluid_name} OutletNode",
                pump_flow_field: loop_flow,
                "Motor Efficiency": pump_efficiency,
                "Design Power Consumption": "autosize",
                **({"Pump Control Type": "Intermittent"} if ice_storage or storage_supply or storage_demand or dhw_design_flow is not None else {}),

            }, ignore_default=False),
        ]
        
        non_functional_pipes = [
            # supply
            IdfObject(pipe_type,{
                "Name": f"{self.idf_loopname} Supply Bypass Pipe",
                "Inlet Node Name": f"{self.idf_loopname} Supply Bypass Pipe InletNode",
                "Outlet Node Name": f"{self.idf_loopname} Supply Bypass Pipe OutletNode",
            }, ignore_default=False),
            IdfObject(pipe_type,{
                "Name": f"{self.idf_loopname} Supply Outlet Pipe",
                "Inlet Node Name": f"{self.idf_loopname} Supply Outlet Pipe InletNode",
                "Outlet Node Name": f"{self.idf_loopname} Supply Outlet Pipe OutletNode",
            }, ignore_default=False),
            # demand
            IdfObject(pipe_type,{
                "Name": f"{self.idf_loopname} Demand Bypass Pipe",
                "Inlet Node Name": f"{self.idf_loopname} Demand Bypass Pipe InletNode",
                "Outlet Node Name": f"{self.idf_loopname} Demand Bypass Pipe OutletNode",
            }, ignore_default=False),
            IdfObject(pipe_type,{
                "Name": f"{self.idf_loopname} Demand Outlet Pipe",
                "Inlet Node Name": f"{self.idf_loopname} Demand Outlet Pipe InletNode",
                "Outlet Node Name": f"{self.idf_loopname} Demand Outlet Pipe OutletNode",
            }, ignore_default=False),
        ]
        
        demand_inlet_type = pipe_type
        demand_inlet_name = f"{self.idf_loopname} Demand Inlet Pipe"
        non_functional_pipes.append(IdfObject(pipe_type, {
            "Name": demand_inlet_name,
            "Inlet Node Name": f"{self.idf_loopname} Demand Inlet Pipe InletNode",
            "Outlet Node Name": f"{self.idf_loopname} Demand Inlet Pipe OutletNode",
        }, ignore_default=False))

        branches = [
            # supply
            IdfObject("Branch",{
                "Name": f"{self.idf_loopname} Supply Inlet",
                "Component 1 Object Type": pump_type,
                "Component 1 Name": pump_name,
                "Component 1 Inlet Node Name" : f"{pump_name} {fluid_name} InletNode" ,
                "Component 1 Outlet Node Name": f"{pump_name} {fluid_name} OutletNode",
            }, ignore_default=False),
            IdfObject("Branch",{
                "Name": f"{self.idf_loopname} Supply Bypass",
                "Component 1 Object Type": pipe_type,
                "Component 1 Name": f"{self.idf_loopname} Supply Bypass Pipe",
                "Component 1 Inlet Node Name" : f"{self.idf_loopname} Supply Bypass Pipe InletNode" ,
                "Component 1 Outlet Node Name": f"{self.idf_loopname} Supply Bypass Pipe OutletNode",
            }, ignore_default=False),
        ]

        # Solar heat is delivered before the splitter. Other sources see only the residual load.
        if isinstance(self, HotWaterSourceGroup) and self.preheater is not None:
            collector = self.preheater
            inlet = branches[0]["Component 1 Outlet Node Name"]
            components += collector.to_idf_main_object(self, 0, inlet_node_name=inlet)
            branches[0]["Component 2 Object Type"] = collector.idf_objtypename
            branches[0]["Component 2 Name"] = collector.idf_get_objname(self, 0)
            branches[0]["Component 2 Inlet Node Name"] = inlet
            branches[0]["Component 2 Outlet Node Name"] = collector.idf_get_outletnodename(self, 0)

        if ice_storage:
            previous_node = f"{pump_name} Water OutletNode"
            for index, storage in enumerate(self.storages):
                name = storage.idf_get_objname(self, index)
                outlet_node = storage.idf_get_outletnodename(self, index)
                components += storage.to_idf_main_object(self, index, inlet_node_name=previous_node)
                branches[0][f"Component {index+2} Object Type"] = storage.idf_objtypename
                branches[0][f"Component {index+2} Name"] = name
                branches[0][f"Component {index+2} Inlet Node Name"] = previous_node
                branches[0][f"Component {index+2} Outlet Node Name"] = outlet_node
                previous_node = outlet_node

        main_branch_names = []
        for index, system in enumerate(self.systems):
            branch_name = f"{self.idf_loopname} Supply MainComponent"
            if len(self.systems) > 1 or storage_supply:
                branch_name += f"_{index+1}"
            main_branch_names.append(branch_name)
            branches.append(
                IdfObject("Branch",{
                    "Name": branch_name,
                    "Component 1 Object Type": system.idf_get_objtypename(self),
                    "Component 1 Name": system.idf_get_objname(self, index),
                    "Component 1 Inlet Node Name" : system.idf_get_inletnodename(self, index),
                    "Component 1 Outlet Node Name": system.idf_get_outletnodename(self, index),
                }, ignore_default=False),
            )

        if storage_supply:
            branch_name = f"{self.idf_loopname} Supply MainComponent"
            branch = IdfObject("Branch", {"Name": branch_name}, ignore_default=True)
            for index, (objtype, name, inlet_node, outlet_node) in enumerate(storage_supply):
                branch[f"Component {index+1} Object Type"] = objtype
                branch[f"Component {index+1} Name"] = name
                branch[f"Component {index+1} Inlet Node Name"] = inlet_node
                branch[f"Component {index+1} Outlet Node Name"] = outlet_node
            branches.append(branch)
            main_branch_names.append(branch_name)

        supply_branchlist = IdfObject("BranchList", {
            "Name": self.idf_supplybranchlistname,
            "Branch 1 Name": f"{self.idf_loopname} Supply Inlet",
            "Branch 2 Name": f"{self.idf_loopname} Supply Bypass",
        }, ignore_default=False)
        for index, branch_name in enumerate(main_branch_names):
            supply_branchlist[f"Branch {index+3} Name"] = branch_name
        supply_branchlist[f"Branch {len(main_branch_names)+3} Name"] = f"{self.idf_loopname} Supply Outlet"

        branches += [
            IdfObject("Branch",{
                "Name": f"{self.idf_loopname} Supply Outlet",
                "Component 1 Object Type": pipe_type,
                "Component 1 Name": f"{self.idf_loopname} Supply Outlet Pipe",
                "Component 1 Inlet Node Name" : f"{self.idf_loopname} Supply Outlet Pipe InletNode" ,
                "Component 1 Outlet Node Name": f"{self.idf_loopname} Supply Outlet Pipe OutletNode",
            }, ignore_default=False),
            # supply: list
            supply_branchlist,
            # demand
            IdfObject("Branch",{
                "Name": f"{self.idf_loopname} Demand Inlet",
                "Component 1 Object Type": demand_inlet_type,
                "Component 1 Name": demand_inlet_name,
                "Component 1 Inlet Node Name" : f"{self.idf_loopname} Demand Inlet Pipe InletNode" ,
                "Component 1 Outlet Node Name": f"{self.idf_loopname} Demand Inlet Pipe OutletNode",
            }, ignore_default=False),
            IdfObject("Branch",{
                "Name": f"{self.idf_loopname} Demand Bypass",
                "Component 1 Object Type": pipe_type,
                "Component 1 Name": f"{self.idf_loopname} Demand Bypass Pipe",
                "Component 1 Inlet Node Name" : f"{self.idf_loopname} Demand Bypass Pipe InletNode" ,
                "Component 1 Outlet Node Name": f"{self.idf_loopname} Demand Bypass Pipe OutletNode",
            }, ignore_default=False),
            IdfObject("Branch",{
                "Name": f"{self.idf_loopname} Demand Outlet",
                "Component 1 Object Type": pipe_type,
                "Component 1 Name": f"{self.idf_loopname} Demand Outlet Pipe",
                "Component 1 Inlet Node Name" : f"{self.idf_loopname} Demand Outlet Pipe InletNode" ,
                "Component 1 Outlet Node Name": f"{self.idf_loopname} Demand Outlet Pipe OutletNode",
            }, ignore_default=False),
            # demand: list
            IdfObject("BranchList", {
               "Name": self.idf_demandbranchlistname,
               "Branch 1 Name": f"{self.idf_loopname} Demand Inlet",
               "Branch 2 Name": f"{self.idf_loopname} Demand Bypass",
               "Branch 3 Name": f"{self.idf_loopname} Demand Outlet",
            }, ignore_default=False),
        ]
        
        demand_branchlist = branches[-1]
        for index, (objtype, name, inlet_node, outlet_node) in enumerate(storage_demand):
            branch_name = f"{name} Charging Branch"
            branches.append(IdfObject("Branch", {
                "Name": branch_name,
                "Component 1 Object Type": objtype,
                "Component 1 Name": name,
                "Component 1 Inlet Node Name": inlet_node,
                "Component 1 Outlet Node Name": outlet_node,
            }, ignore_default=True))
            demand_branchlist[f"Branch {index+3} Name"] = branch_name
        demand_branchlist[f"Branch {len(storage_demand)+3} Name"] = f"{self.idf_loopname} Demand Outlet"

        connectors = [
            # supply
            IdfObject("Connector:Splitter", {
                "Name": self.idf_supplysplittername,
                "Inlet Branch Name": f"{self.idf_loopname} Supply Inlet",
            }, ignore_default=False),
            IdfObject("Connector:Mixer", {
                "Name": self.idf_supplymixername,
                "Outlet Branch Name": f"{self.idf_loopname} Supply Outlet",
            }, ignore_default=False),
            IdfObject("ConnectorList",{
                "Name": f"{self.idf_loopname} Supply Connectors",
                "Connector 1 Object Type": "Connector:Splitter",
                "Connector 1 Name"       : self.idf_supplysplittername,
                "Connector 2 Object Type": "Connector:Mixer",
                "Connector 2 Name"       : self.idf_supplymixername,
            }, ignore_default=False),
            # demand
            IdfObject("Connector:Splitter", {
                "Name": self.idf_demandsplittername,
                "Inlet Branch Name": f"{self.idf_loopname} Demand Inlet",
                "Outlet Branch 1 Name": f"{self.idf_loopname} Demand Bypass",
            }, ignore_default=False),
            IdfObject("Connector:Mixer", {
                "Name": self.idf_demandmixername,
                "Outlet Branch Name": f"{self.idf_loopname} Demand Outlet",
                "Inlet Branch 1 Name": f"{self.idf_loopname} Demand Bypass",
            }, ignore_default=False),
            IdfObject("ConnectorList",{
                "Name": f"{self.idf_loopname} Demand Connectors",
                "Connector 1 Object Type": "Connector:Splitter",
                "Connector 1 Name"       : self.idf_demandsplittername,
                "Connector 2 Object Type": "Connector:Mixer",
                "Connector 2 Name"       : self.idf_demandmixername,
            }, ignore_default=False),
        ]
        for index, branch_name in enumerate(main_branch_names):
            connectors[0][f"Outlet Branch {index+1} Name"] = branch_name
            connectors[1][f"Inlet Branch {index+1} Name"] = branch_name
        connectors[0][f"Outlet Branch {len(main_branch_names)+1} Name"] = f"{self.idf_loopname} Supply Bypass"
        connectors[1][f"Inlet Branch {len(main_branch_names)+1} Name"] = f"{self.idf_loopname} Supply Bypass"
        
        for index, (_, name, _, _) in enumerate(storage_demand):
            connectors[3][f"Outlet Branch {index+2} Name"] = f"{name} Charging Branch"
            connectors[4][f"Inlet Branch {index+2} Name"] = f"{name} Charging Branch"

        if storage_supply and not self.systems:
            operation_type = "PlantEquipmentOperation:ComponentSetpoint"
            operation = IdfObject(operation_type, {"Name": f"{self.idf_loopname} Operation"}, ignore_default=True)
            operation_components = [
                (objtype, name, inlet_node, outlet_node, "autosize", "Cooling")
                for objtype, name, inlet_node, outlet_node in storage_supply
            ]
            loop_controls = [operation]
            for index, (objtype, name, inlet_node, outlet_node, flow_rate, op_type) in enumerate(operation_components):
                operation[f"Equipment {index+1} Object Type"] = objtype
                operation[f"Equipment {index+1} Name"] = name
                operation[f"Demand Calculation {index+1} Node Name"] = inlet_node
                operation[f"Component {index+1} Flow Rate"] = flow_rate
                operation[f"Operation {index+1} Type"] = op_type
                if objtype == "ThermalStorage:ChilledWater:Mixed":
                    operation[f"Setpoint {index+1} Node Name"] = f"{self.idf_loopname} Supply Outlet Pipe OutletNode"
                else:
                    operation[f"Setpoint {index+1} Node Name"] = outlet_node
                    schedule = "StorageSetpointTemperature" if objtype == "ThermalStorage:Ice:Simple" else "SetpointTemperature"
                    loop_controls.append(IdfObject("SetpointManager:Scheduled", {
                        "Name": f"{name} StorageSetpointManager",
                        "Control Variable": "Temperature",
                        "Schedule Name": f"{self.idf_loopname} {schedule}",
                        "Setpoint Node or NodeList Name": outlet_node,
                    }, ignore_default=True))
        else:
            loop_controls = [
                IdfObject("PlantEquipmentList", {"Name": f"{self.idf_loopname} EquipmentList"}, ignore_default=False),
                IdfObject(operation_type, {
                    "Name": f"{self.idf_loopname} Operation",
                    "Load Range 1 Lower Limit": 0,
                    "Load Range 1 Upper Limit": 1E20,
                    "Range 1 Equipment List Name": f"{self.idf_loopname} EquipmentList",
                }, ignore_default=False),
            ]
            equipment = [
                (system.idf_get_objtypename(self), system.idf_get_objname(self, index))
                for index, system in enumerate(self.systems)
            ] + [
                (objtype, name)
                for objtype, name, _, _ in storage_supply
                if objtype == "HeatExchanger:FluidToFluid"
            ]
            for index, (objtype, name) in enumerate(equipment):
                loop_controls[0][f"Equipment {index+1} Object Type"] = objtype
                loop_controls[0][f"Equipment {index+1} Name"] = name

        loop_controls += [
            IdfObject("PlantEquipmentOperationSchemes", {
                "Name": f"{self.idf_loopname} OperationScheme",
                "Control Scheme 1 Object Type": operation_type,
                "Control Scheme 1 Name": f"{self.idf_loopname} Operation",
                "Control Scheme 1 Schedule Name": "ALLON"
            }, ignore_default=False),
            # setpoint
            IdfObject("SetpointManager:Scheduled", {
                "Name":  f"{self.idf_loopname} SetpointManager",
                "Control Variable": "Temperature",
                "Schedule Name": f"{self.idf_loopname} SetpointTemperature",
                "Setpoint Node or NodeList Name": f"{self.idf_loopname} Supply Outlet Pipe OutletNode",     
            }, ignore_default=False),
            # availability
            IdfObject("AvailabilityManager:Scheduled", {
                "Name": f"{self.idf_loopname} AvailabilityManager",
                "Schedule Name": "ALLON",
            }, ignore_default=False),
            IdfObject("AvailabilityManagerAssignmentList", {
                "Name": f"{self.idf_loopname} AvailabilityManagerAssignmentList",
                "Availability Manager 1 Object Type": "AvailabilityManager:Scheduled",
                "Availability Manager 1 Name": f"{self.idf_loopname} AvailabilityManager",
            }, ignore_default=False)
        ]
        
        if ice_storage:
            # Ice stays upstream in series. Its physical charge/discharge
            # setpoint remains separate from the parallel chiller load scheme.
            for index, storage in enumerate(self.storages):
                loop_controls.append(IdfObject("SetpointManager:Scheduled", {
                    "Name": f"{storage.idf_get_objname(self, index)} StorageSetpointManager",
                    "Control Variable": "Temperature",
                    "Schedule Name": f"{self.idf_loopname} StorageSetpointTemperature",
                    "Setpoint Node or NodeList Name": storage.idf_get_outletnodename(self, index),
                }, ignore_default=True))
            for index, system in enumerate(self.systems):
                loop_controls.append(IdfObject("SetpointManager:Scheduled", {
                    "Name": f"{system.idf_get_objname(self, index)} StorageSetpointManager",
                    "Control Variable": "Temperature",
                    "Schedule Name": f"{self.idf_loopname} SetpointTemperature",
                    "Setpoint Node or NodeList Name": system.idf_get_outletnodename(self, index),
                }, ignore_default=True))
            loop_controls += [
                IdfObject("Schedule:Compact", [
                    f"{self.idf_loopname} SetpointTemperature", None,
                    "Through: 4/30", "For: AllDays", "Until: 24:00", setpoint_temperature,
                    "Through: 9/30", "For: AllDays",
                    "Until: 09:00", -5, "Until: 23:00", setpoint_temperature, "Until: 24:00", -5,
                    "Through: 12/31", "For: AllDays", "Until: 24:00", setpoint_temperature,
                ], ignore_default=True),
                IdfObject("FluidProperties:GlycolConcentration", {
                    "Name": f"{self.idf_loopname} EthyleneGlycol40Percent",
                    "Glycol Type": "EthyleneGlycol",
                    "Glycol Concentration": 0.4,
                }, ignore_default=True),
            ] + self.to_idf_storage_schedule_object(setpoint_temperature) + self.to_idf_ice_storage_control_object(setpoint_temperature)
        else:
            loop_controls.append(IdfObject("Schedule:Constant", {
                "Name": f"{self.idf_loopname} SetpointTemperature",
                "Hourly Value": setpoint_temperature,
            }, ignore_default=False))

        if isinstance(self, SteamSourceGroup):
            for index, system in enumerate(self.systems):
                loop_controls.append(
                    IdfObject("SetpointManager:Scheduled", {
                        "Name": f"{system.idf_get_objname(self, index)} SetpointManager",
                        "Control Variable": "Temperature",
                        "Schedule Name": f"{self.idf_loopname} SetpointTemperature",
                        "Setpoint Node or NodeList Name": system.idf_get_outletnodename(self, index),
                    }, ignore_default=False),
                )
        
        loop = [
            IdfObject("PlantLoop", {
                "Name": self.idf_loopname,
                "Plant Equipment Operation Scheme Name": f"{self.idf_loopname} OperationScheme",
                "Loop Temperature Setpoint Node Name": f"{self.idf_loopname} Supply Outlet Pipe OutletNode",
                "Minimum Loop Temperature": -10 if ice_storage else 0.1,
                "Maximum Loop Temperature": maximum_temperature,
                "Maximum Loop Flow Rate": loop_flow,
                "Plant Side Inlet Node Name" : f"{pump_name} {fluid_name} InletNode",
                "Plant Side Outlet Node Name": f"{self.idf_loopname} Supply Outlet Pipe OutletNode",
                "Plant Side Branch List Name": self.idf_supplybranchlistname,
                "Plant Side Connector List Name": f"{self.idf_loopname} Supply Connectors",
                "Demand Side Inlet Node Name" : f"{self.idf_loopname} Demand Inlet Pipe InletNode",
                "Demand Side Outlet Node Name": f"{self.idf_loopname} Demand Outlet Pipe OutletNode",
                "Demand Side Branch List Name": self.idf_demandbranchlistname,
                "Demand Side Connector List Name": f"{self.idf_loopname} Demand Connectors",
                "Availability Manager List Name": f"{self.idf_loopname} AvailabilityManagerAssignmentList",
                "Fluid Type": "UserDefinedFluidType" if ice_storage else fluid_name,
                "Load Distribution Scheme": distribution,
                **({"User Defined Fluid Type": f"{self.idf_loopname} EthyleneGlycol40Percent"} if ice_storage else {}),
            }, ignore_default=False),
            IdfObject("Sizing:Plant",{
                "Plant or Condenser Loop Name": self.idf_loopname,
                "Loop Type": sizing_type,
                "Design Loop Exit Temperature": setpoint_temperature,
                "Loop Design Temperature Difference": temperature_difference,
            })
        ]
        
        return components + non_functional_pipes + branches + connectors + loop_controls + loop

class HotWaterSourceGroup(SourceGroup):

    supported_sources = (
        Boiler               ,
        DistrictHeating      ,
        HydronicHeatPump     ,
        SolarThermalCollector,
        )

    def __init__(self,
        name   :str,
        systems:list[SourceSystem],
        *,
        pump_type:str|None=None,
        ) -> None:

        self.collectors = [system for system in systems if isinstance(system, SolarThermalCollector)]
        auxiliary = [system for system in systems if not isinstance(system, SolarThermalCollector)]
        # A collector field occupies one branch on its own, or preheats the common inlet.
        self.preheater = self.collectors[0] if auxiliary and self.collectors else None
        super().__init__(name, auxiliary or self.collectors[:1])
        self.pump_type = "variable" if pump_type is None else pump_type

    @property
    def setpoint_temperature(self) -> int|float:
        setting_source = self._direct_source
        if setting_source is None and len(self.systems) == 1:
            setting_source = self.systems[0]
        if isinstance(setting_source, Boiler):
            return setting_source.setpoint_temperature
        if all(isinstance(system, DistrictHeating) for system in self.systems):
            return DistrictHeating.SETPOINT_TEMPERATURE_DEFAULT
        return 60



class SteamSourceGroup(SourceGroup):

    supported_sources = (SteamBoiler,)

    @property
    def setpoint_temperature(self) -> int|float:
        setting_source = self._direct_source
        if setting_source is None and len(self.systems) == 1:
            setting_source = self.systems[0]
        if setting_source is not None:
            return setting_source.setpoint_temperature
        return 100

    @property
    def degree_of_subcooling(self) -> int|float:
        setting_source = self._direct_source
        if setting_source is None and len(self.systems) == 1:
            setting_source = self.systems[0]
        if setting_source is not None:
            return setting_source.degree_of_subcooling
        return 5


class ChilledWaterSourceGroup(SourceGroup):

    supported_sources = (
        Chiller          ,
        DirectFiredAbsorptionChiller,
        DistrictCooling  ,
        HydronicHeatPump ,
    )

    def __init__(self,
        name     :str,
        systems  :list[SourceSystem],
        storages :list[HeatStorageSystem],
        pump_type:str,
        ) -> None:

        super().__init__(name, systems)
        self.pump_type = pump_type
        self.storages  =  storages

    @property
    def setpoint_temperature(self) -> int|float:
        setting_source = self._direct_source
        if setting_source is None and len(self.systems) == 1:
            setting_source = self.systems[0]
        if isinstance(setting_source, (Chiller, DirectFiredAbsorptionChiller)):
            return setting_source.setpoint_temperature
        if all(isinstance(system, DistrictCooling) for system in self.systems):
            return DistrictCooling.SETPOINT_TEMPERATURE_DEFAULT
        return 6
    
    def to_idf_storage_heat_exchanger_object(self,
        name:str, inlet_node_name:str|None=None,
        *, load_based:bool=False,
        ) -> list[IdfObject]:

        return [
            IdfObject("HeatExchanger:FluidToFluid", {
                "Name": name,
                "Availability Schedule Name": "ALLON",
                "Loop Demand Side Inlet Node Name": f"{name} SourceWater InletNode",
                "Loop Demand Side Outlet Node Name": f"{name} SourceWater OutletNode",
                "Loop Demand Side Design Flow Rate": "autosize",
                "Loop Supply Side Inlet Node Name": f"{name} ChilledWater InletNode" if inlet_node_name is None else inlet_node_name,
                "Loop Supply Side Outlet Node Name": f"{name} ChilledWater OutletNode",
                "Loop Supply Side Design Flow Rate": "autosize",
                "Heat Exchange Model Type": "Ideal",
                "Heat Exchanger U-Factor Times Area Value": "autosize",
                "Control Type": "OperationSchemeModulated" if load_based else "CoolingSetpointModulated",
                "Heat Exchanger Setpoint Node Name": f"{name} ChilledWater OutletNode",
                "Minimum Temperature Difference to Activate Heat Exchanger": 0.1,
                "Heat Transfer Metering End Use Type": "LoopToLoop",
            }, ignore_default=True),
        ]
    
    def to_idf_storage_schedule_object(self, storage_temperature:int|float) -> list[IdfObject]:

        return [
            IdfObject("Schedule:Compact", [
                f"{self.idf_loopname} StorageCharging", None,
                "Through: 4/30", "For: AllDays", "Until: 24:00", 0,
                "Through: 9/30", "For: AllDays",
                "Until: 09:00", 1,
                "Until: 23:00", 0,
                "Until: 24:00", 1,
                "Through: 12/31", "For: AllDays", "Until: 24:00", 0,
            ], ignore_default=True),
            IdfObject("Schedule:Constant", {
                "Name": f"{self.idf_loopname} StorageSetpointTemperature",
                "Hourly Value": storage_temperature,
            }, ignore_default=True),
            IdfObject("Schedule:Constant", {
                "Name": f"{self.idf_loopname} StorageAmbientTemperature",
                "Hourly Value": 25,
            }, ignore_default=True),
        ]

    def to_idf_ice_storage_control_object(self,
        setpoint_temperature:int|float,
        ) -> list[IdfObject]:

        prefix = "IceStorage_" + self.idf_loopname.encode().hex()
        objects = [
            IdfObject("EnergyManagementSystem:Sensor", [
                f"{prefix}_Clock", f"{self.idf_loopname} StorageCharging", "Schedule Value",
            ]),
            IdfObject("EnergyManagementSystem:Actuator", [
                f"{prefix}_Setpoint", f"{self.idf_loopname} SetpointTemperature",
                "Schedule:Compact", "Schedule Value",
            ]),
        ]
        lines = [f"SET {prefix}_ChargeNeeded = 0"]
        for index, storage in enumerate(self.storages):
            if not isinstance(storage, IceStorage):
                continue
            name = f"{prefix}_Tank{index+1}"
            run = f"{prefix}_Run{index+1}"
            # EP 26.2 SimpleIceStorageData::simulate computes actual tank
            # heat transfer from inlet temperature, flow and outlet setpoint.
            # The plant component actuator supplies only its run permission.
            # https://github.com/NatLabRockies/EnergyPlus/blob/v26.2.0/src/EnergyPlus/IceThermalStorage.cc
            objects.append(IdfObject("EnergyManagementSystem:Actuator", [
                run, storage.idf_get_objname(self, index),
                "Plant Component ThermalStorage:Ice:Simple", "On/Off Supervisory",
            ]))
            lines.append(f"SET {run} = 1")
            objects.append(IdfObject("EnergyManagementSystem:Sensor", [
                name, storage.idf_get_objname(self, index), "Ice Thermal Storage End Fraction",
            ]))
            lines += [f"IF {name} < 0.995", f"  SET {prefix}_ChargeNeeded = 1", "ENDIF"]

        lines += [
            f"SET {prefix}_Setpoint = Null",
            f"IF (WarmupFlag == 0) && (({prefix}_Clock <= 0) || ({prefix}_ChargeNeeded == 0))",
            f"  SET {prefix}_Setpoint = {setpoint_temperature:g}",
            "ENDIF",
        ]
        objects.append(IdfObject("EnergyManagementSystem:Actuator", [
            f"{prefix}_ChargeFlow", f"{self.idf_loopname} IceChargeRecirculation FlowFraction",
            "Schedule:Constant", "Schedule Value",
        ]))
        lines += [
            f"SET {prefix}_ChargeFlow = 0",
            f"IF (WarmupFlag == 0) && ({prefix}_Clock > 0) && ({prefix}_ChargeNeeded > 0)",
            f"  SET {prefix}_ChargeFlow = 1",
            "ENDIF",
        ]
        return objects + [
            IdfObject("EnergyManagementSystem:GlobalVariable", [f"{prefix}_ChargeNeeded"]),
            IdfObject("EnergyManagementSystem:Program", [f"{prefix}_Program", *lines]),
            IdfObject("EnergyManagementSystem:ProgramCallingManager", [
                f"{prefix}_Manager", "AfterPredictorBeforeHVACManagers", f"{prefix}_Program",
            ]),
        ]
        
    def idf_get_ice_storage_group(self) -> ChilledWaterSourceGroup:

        return ChilledWaterSourceGroup(
            f"$STORAGE_ICE$:{self.name}",
            [system for system in self.systems if isinstance(system, Chiller)],
            [storage for storage in self.storages if isinstance(storage, IceStorage)],
            "variable",
        )

    def to_idf_ice_pump_control_object(self, objects:list[IdfObject]) -> list[IdfObject]:

        if not any(isinstance(storage, IceStorage) for storage in self.storages):
            return []

        ice_group = self.idf_get_ice_storage_group()
        prefix = "IceStorage_" + ice_group.idf_loopname.encode().hex()

        primary_schedule = f"{ice_group.idf_loopname} IcePumpAvailability"
        flow_limit_schedule = f"{ice_group.idf_loopname} IceChargeFlowLimit"
        pump_name = f"VSDPump_for_{ice_group.idf_objname}"
        water_pump_name = f"{'ConstantPump' if self.pump_type == 'constant' else 'VSDPump'}_for_{self.idf_objname}"
        pump_schedules = {pump_name: flow_limit_schedule}
        pump_schedules.update({
            f"VSDPump_for_{chiller.coolingtower.idf_get_objname(chiller, ice_group, index)}": primary_schedule
            for index, chiller in enumerate(ice_group.systems)
            if isinstance(chiller, Chiller) and chiller.coolingtower is not None
        })
        for obj in objects:
            if obj.idd.name in ("Pump:ConstantSpeed", "Pump:VariableSpeed") and obj["Name"] in pump_schedules:
                obj["Pump Flow Rate Schedule Name"] = pump_schedules[obj["Name"]]

        # Charge-side volume turns over at least enough to reach within 0.1 K
        # of -5 C over the existing charge window. Normal cooling uses native flow.
        loop = next(obj for obj in objects if obj.idd.name == "PlantLoop" and obj["Name"] == ice_group.idf_loopname)
        charge_fraction = float(loop["Loop Circulation Time"] or 2) / 600 * math.log((self.setpoint_temperature + 4) / 0.1)
        charge_mass = sum(storage.capacity for storage in ice_group.storages) / 10 * 1000 / (3600 * 4)
        control_objects = [
            IdfObject("Schedule:Constant", {"Name": primary_schedule, "Hourly Value": 1}),
            IdfObject("Schedule:Constant", {"Name": flow_limit_schedule, "Hourly Value": 1}),
            IdfObject("EnergyManagementSystem:Sensor", [f"{prefix}_WaterFlow", water_pump_name, "Pump Mass Flow Rate"]),
            IdfObject("EnergyManagementSystem:InternalVariable", [f"{prefix}_WaterRatedFlow", water_pump_name, "Pump Maximum Mass Flow Rate"]),
            IdfObject("EnergyManagementSystem:InternalVariable", [f"{prefix}_RatedMassFlow", pump_name, "Pump Maximum Mass Flow Rate"]),
            IdfObject("EnergyManagementSystem:Actuator", [f"{prefix}_Pump", primary_schedule, "Schedule:Constant", "Schedule Value"]),
            IdfObject("EnergyManagementSystem:Actuator", [f"{prefix}_FlowLimit", flow_limit_schedule, "Schedule:Constant", "Schedule Value"]),
        ]
        # Both source operation and charge flow should be permitted for actual
        # water-side demand; no-load charging only needs its design charge flow.
        lines = [
            f"SET {prefix}_Pump = 1",
            f"SET {prefix}_FlowLimit = 1",
            f"IF (WarmupFlag == 0) && (Holiday <> 2) && (Holiday <> 3)",
            f"  SET {prefix}_FlowLimit = 0",
            f"  IF {prefix}_WaterRatedFlow > 0",
            f"    SET {prefix}_FlowLimit = @Max 0 ({prefix}_WaterFlow / {prefix}_WaterRatedFlow)",
            "  ENDIF",
            f"  IF ({prefix}_Clock > 0) && ({prefix}_ChargeNeeded > 0) && ({prefix}_RatedMassFlow > 0)",
            f"    SET {prefix}_FlowLimit = {prefix}_FlowLimit + (@Max {charge_fraction:.12g} ({charge_mass:.12g} / {prefix}_RatedMassFlow))",
            "  ENDIF",
            f"  SET {prefix}_FlowLimit = @Min 1 {prefix}_FlowLimit",
            f"  IF {prefix}_FlowLimit <= 0",
            f"    SET {prefix}_Pump = 0",
            "  ENDIF",
            "ENDIF",
        ]
        return control_objects + [
            IdfObject("EnergyManagementSystem:Program", [f"{prefix}_PumpProgram", *lines]),
            IdfObject("EnergyManagementSystem:ProgramCallingManager", [
                f"{prefix}_DemandManager", "InsideHVACSystemIterationLoop", f"{prefix}_PumpProgram",
            ]),
        ]
        
    def to_idf_storage_object(self, *, source_temperatures:dict|None=None) -> list[IdfObject]:

        # Direct water storage: every tank on the common water inlet side.
        # Independent brine loop serves water loop through a native heat exchanger.
        storages = [storage for storage in self.storages if isinstance(storage, ChilledWaterStorage)]
        ice = any(isinstance(storage, IceStorage) for storage in self.storages)
        group = ChilledWaterSourceGroup(
            self.name, [system for system in self.systems if not ice or not isinstance(system, Chiller)], [], self.pump_type
        )
        charge_temperature = self.setpoint_temperature - 1
        storage_temperature = self.setpoint_temperature - 0.5
        recirculation_name = f"{self.idf_loopname} StorageChargeRecirculation"
        recirculation_inlet = f"{recirculation_name} InletNode"
        recirculation_outlet = f"{recirculation_name} OutletNode"
        recirculation_flow_schedule = f"{recirculation_name} FlowFraction"
        components, supply = [], []
        if ice:
            ice_group = self.idf_get_ice_storage_group()
            name = f"{self.idf_loopname} DirectCoolingHeatExchanger"
            components += self.to_idf_storage_heat_exchanger_object(name, load_based=bool(group.systems))
            supply = [("HeatExchanger:FluidToFluid", name, f"{name} ChilledWater InletNode", f"{name} ChilledWater OutletNode")]
            components += SourceGroup.to_idf_object(
                ice_group,
                storage_demand=[("HeatExchanger:FluidToFluid", name, f"{name} SourceWater InletNode", f"{name} SourceWater OutletNode")],
                storage_setpoint=self.setpoint_temperature-1,
                source_temperatures=source_temperatures,
            )
        loop_objects = SourceGroup.to_idf_object(
            group,
            storage_supply=supply,
            storage_demand=(("LoadProfile:Plant", recirculation_name, recirculation_inlet, recirculation_outlet),) if storages else (),
            storage_setpoint=self.setpoint_temperature,
            source_temperatures=source_temperatures,
        )
        if not storages:
            return components + loop_objects

        main_branch = next(obj for obj in loop_objects if obj.idd.name == "Branch" and obj["Name"] == f"{self.idf_loopname} Supply Inlet")
        previous_node = main_branch["Component 1 Outlet Node Name"]
        for index, storage in enumerate(storages):
            tank = storage.to_idf_main_object(self, index)[0]
            outlet_node = storage.idf_get_outletnodename(self, index)
            tank["Use Side Inlet Node Name"] = previous_node
            tank["Use Side Outlet Node Name"] = outlet_node
            for field in (
                "Source Side Inlet Node Name", "Source Side Outlet Node Name",
                "Source Side Availability Schedule Name", "Source Side Design Flow Rate", "Tank Recovery Time",
            ):
                tank[field] = None
            components.append(tank)
            main_branch[f"Component {index+2} Object Type"] = storage.idf_objtypename
            main_branch[f"Component {index+2} Name"] = storage.idf_get_objname(self,index)
            main_branch[f"Component {index+2} Inlet Node Name"] = previous_node
            main_branch[f"Component {index+2} Outlet Node Name"] = outlet_node
            previous_node = outlet_node

        recovery_time = 10 * Unit.HOUR2SEC
        start_temperature = storage_temperature + 4
        stop_temperature = storage_temperature + 0.1
        charge_flow_rate = sum(storage.volume for storage in storages) / recovery_time * math.log(
            (start_temperature - charge_temperature) / (stop_temperature - charge_temperature)
        )
        prefix = f"WaterTES_{self.name.encode('utf-8').hex()}"
        charge_schedule = f"{self.idf_loopname} StorageCharging"
        loop_setpoint = f"{self.idf_loopname} SetpointTemperature"
        for index, storage in enumerate(storages):
            components.append(IdfObject("EnergyManagementSystem:Sensor", [
                f"{prefix}_TankTemperature{index}", storage.idf_get_objname(self,index),
                "Chilled Water Thermal Storage Tank Final Tank Temperature",
            ]))
        condition = " || ".join(f"({prefix}_TankTemperature{index} > {stop_temperature:g})" for index in range(len(storages)))
        return components + loop_objects + [
            IdfObject("LoadProfile:Plant", {
                "Name": recirculation_name, "Inlet Node Name": recirculation_inlet, "Outlet Node Name": recirculation_outlet,
                "Load Schedule Name": "ALLOFF", "Peak Flow Rate": charge_flow_rate,
                "Flow Rate Fraction Schedule Name": recirculation_flow_schedule, "Plant Loop Fluid Type": "Water",
            }),
            IdfObject("Schedule:Constant", {"Name": recirculation_flow_schedule, "Hourly Value": 0}),
            IdfObject("EnergyManagementSystem:Sensor", [f"{prefix}_ChargeWindow", charge_schedule, "Schedule Value"]),
            IdfObject("EnergyManagementSystem:Actuator", [f"{prefix}_ChargeFlow", recirculation_flow_schedule, "Schedule:Constant", "Schedule Value"]),
            IdfObject("EnergyManagementSystem:Actuator", [f"{prefix}_LoopSetpoint", loop_setpoint, "Schedule:Constant", "Schedule Value"]),
            IdfObject("EnergyManagementSystem:Program", [
                f"{prefix}_Program",
                f"SET {prefix}_ChargeFlow = 0",
                f"SET {prefix}_LoopSetpoint = {self.setpoint_temperature:g}",
                f"IF (WarmupFlag == 0) && ({prefix}_ChargeWindow > 0) && ({condition})",
                f"  SET {prefix}_ChargeFlow = 1",
                f"  SET {prefix}_LoopSetpoint = {charge_temperature:g}",
                "ENDIF",
            ]),
            IdfObject("EnergyManagementSystem:ProgramCallingManager", [f"{prefix}_Manager", "AfterPredictorBeforeHVACManagers", f"{prefix}_Program"]),
        ] + self.to_idf_storage_schedule_object(storage_temperature)

    def to_idf_object(self, *, source_temperatures:dict|None=None) -> list[IdfObject]:

        if not self.storages:
            return super().to_idf_object(source_temperatures=source_temperatures)

        has_ice = any(isinstance(storage, IceStorage) for storage in self.storages)

        if has_ice and not any(isinstance(system, Chiller) for system in self.systems):
            raise ValueError("Ice storage requires electric chillers.")

        return self.to_idf_storage_object(source_temperatures=source_temperatures)
    

class RefrigerantSourceGroup(SourceGroup):

    supported_sources = (HeatPump,)

    @property
    def heatable(self) -> bool:
        return any(system.heatable for system in self.systems)

    @property
    def coolable(self) -> bool:
        return any(system.coolable for system in self.systems)

    @property
    def idf_terminalunitlistname(self) -> str:
        if self._direct_source is not None:
            return self._direct_source.idf_terminalunitlistname
        return f"Terminal_Units_for_{self.idf_loopname}"

    def idf_get_groups(self) -> list[RefrigerantSourceGroup]:

        systems_by_fuel = {}
        for sys in self.systems:
            if sys.fuel not in systems_by_fuel:
                systems_by_fuel[sys.fuel] = []
            systems_by_fuel[sys.fuel].append(sys)
            
        if len(systems_by_fuel) == 1:
            return [self]

        else:
            return [
                RefrigerantSourceGroup(f"{self.name}:{fuel.value}", systems)
                for fuel, systems in systems_by_fuel.items()
            ]

    @staticmethod
    def _get_capacity_and_cop(
        capacities:list[int|float|None],
        cops      :list[int|float],
        design_capacity:float|None=None,
        ) -> tuple[int|float|None, float]:

        active = [(capacity, cop) for capacity, cop in zip(capacities, cops) if capacity != 0]
        if not active:
            return 0, sum(cops) / len(cops)

        capacities, cops = map(list, zip(*active))
        defined = [capacity for capacity in capacities if capacity is not None]
        # EnergyPlus 26.2 I/O Reference: Gross Rated Heating/Cooling COP.
        # https://bigladdersoftware.com/epx/docs/26-2/input-output-reference/group-variable-refrigerant-flow-equipment.html
        # Equivalent rated input (electric or fuel energy rate) is sum(Q_i/COP_i).
        # Therefore COP_equiv = sum(Q_i) / sum(Q_i/COP_i).
        # Equal-capacity Autosize members give the harmonic mean.
        # The same fuel group uses the existing common EP capacity/EIR curves.
        if not defined:
            return None, len(cops) / sum(1 / cop for cop in cops)

        if len(defined) < len(capacities) and design_capacity is not None:
            # Reuse plant/terminal sizing rule: keep fixed capacity, and give
            # Auto members at least an equal share or the residual design load.
            shares = allocate_shares([
                None if capacity is None else capacity / design_capacity
                for capacity in capacities
            ]) if design_capacity > 0 else [0] * len(capacities)
            capacities = [
                share * design_capacity if capacity is None else capacity
                for capacity, share in zip(capacities, shares)
            ]
            defined = capacities

        defined_total = sum(defined)
        average_capacity = defined_total / len(defined)
        weights = [
            capacity if capacity is not None else average_capacity
            for capacity in capacities
        ]
        capacity = defined_total if len(defined) == len(capacities) else None
        cop = sum(weights) / sum(weight / rated_cop for weight, rated_cop in zip(weights, cops))

        return capacity, cop

    @property
    def requires_capacity_sizing(self) -> bool:

        return any(
            None in capacities and any(_positive(capacity) for capacity in capacities)
            for group in self.idf_get_groups()
            for capacities in (
                [system.heating_capacity for system in group.systems],
                [system.cooling_capacity for system in group.systems],
            )
        )

    def apply_capacity_sizing(self, idf:IDF, data:dict|None, changes:list, skipped:list) -> None:

        for group in self.idf_get_groups():
            heatpump = group.systems[0]
            kind = heatpump.idf_objtypename
            name = heatpump.idf_get_objname(group, 0)
            for mode, capacity_field, description in (
                ("heating", "Gross Rated Heating Capacity", "Rated Total Heating Capacity"),
                ("cooling", "Gross Rated Total Cooling Capacity", "Rated Total Cooling Capacity (gross)"),
            ):
                capacities = [getattr(system, mode + "_capacity") for system in group.systems]
                if None not in capacities or not any(_positive(capacity) for capacity in capacities):
                    continue

                # Normal weather-backed annual Use: final native EIO outdoor rating,
                # after terminal resizing (no extra sizing run).
                # If no valid size is available, retain the explicit fixed capacity.
                design = _component_size(data, kind, name, description, "W", ("design size ",))
                if design is None or not math.isfinite(design) or design < 0:
                    skipped.append(("refrigerant", name, mode, "missing EP design capacity; fixed capacity retained"))
                    design = 0
                capacity, cop = self._get_capacity_and_cop(
                    capacities, [getattr(system, mode + "_cop") for system in group.systems], design,
                )
                obj = next(obj for obj in idf[kind] if obj["Heat Pump Name"] == name)
                obj[capacity_field] = capacity
                obj[f"Gross Rated {mode.title()} COP"] = cop
                changes.append(("refrigerant", group.name, mode.title(), kind, name, "autosize", capacity))

    @staticmethod
    def combine_part_load_curve(
        capacities:list[float],
        cops:list[float],
        eir_curve:IdfObject,
        plf_curve:IdfObject,
        minimum_plr:float,
        ) -> tuple[list[float], list[float]]:

        # EP 26.2 VRF power = rated power * CAPFT * EIRFT * EIRFPLR * runtime fraction.
        # https://github.com/NatLabRockies/EnergyPlus/blob/v26.2.0/src/EnergyPlus/HVACVariableRefrigerantFlow.cc#L1125-L1183
        # Preserve the existing native EIR and PLF curves for each outdoor unit.
        # Average cyclic shifts of the sequential dispatch order, with equal time weights.
        capacity = sum(capacities)
        shares = [q/capacity for q in capacities]
        weights = [q/cop for q,cop in zip(capacities,cops)]
        rated_power = sum(weights)
        n = len(shares)
        full_modifier = _evaluate_rating_curve(eir_curve, 1)
        # 0.1 %-point grid: one thousand intervals, independent of group size.
        plrs = [i/1000 for i in range(1001)]
        orders = []

        for start in range(n):
            order = [(start+i)%n for i in range(n)]
            starts = [0.0]
            powers = [0.0]
            for i in order:
                starts.append(starts[-1] + shares[i])
                powers.append(powers[-1] + weights[i]*full_modifier)
            orders.append((order, starts, powers))

        modifiers = []
        for plr in plrs:
            power = 0.0
            for order, starts, powers in orders:
                k = min(n, bisect_right(starts, plr)-1)
                power += powers[k]
                if k == n:
                    continue
                i = order[k]
                p = min(1.0, max(0.0, (plr-starts[k])/shares[i]))
                if p == 0:
                    continue
                runtime = min(1.0, p/minimum_plr) if minimum_plr > 0 else 1.0
                runtime = min(1.0, runtime/max(0.7, _evaluate_rating_curve(plf_curve, runtime)))
                power += weights[i] * _evaluate_rating_curve(eir_curve, max(p,minimum_plr)) * runtime
            modifiers.append(power / (rated_power*n))

        return plrs, modifiers

    @staticmethod
    def correct_ratings(
        idf:IDF, group:RefrigerantSourceGroup, obj:IdfObject,
        mode:str, capacity_field:str, capacities:list, cops:list,
        sizing:dict|None, auxiliaries:dict,
        ) -> tuple[list, list]:

        if not any(system.net_rating for system in group.systems):
            return capacities, cops
        if not all(system.net_rating for system in group.systems):
            raise ValueError("Do not combine net and gross VRF ratings in one fuel group.")

        name = obj["Heat Pump Name"]
        description = "Rated Total Heating Capacity" if mode == "Heating" else "Rated Total Cooling Capacity (gross)"
        total = obj[capacity_field]
        autosized = _auto(total)
        if autosized:
            total = _component_size(sizing, obj.idd.name, name, description, "W",
                                    ("user-specified ", "design size "))
        if not _positive(total):
            warnings.warn(f"VRF rating correction skipped: missing {mode} capacity for {name}.")
            return capacities, cops

        resolved = [q if q is not None else
                    max(0.0, (total - sum(v for v in capacities if v is not None)) / capacities.count(None))
                    for q in capacities]
        if not _positive(sum(resolved)):
            return capacities, cops
        rating = HeatPump("Rating", Fuel.ELECTRICITY, 1, 1, 1, 1)
        indoor, outdoor, wetbulb, sign = (20, 7, 6, -1) if mode == "Heating" else (19, 35, 24, 1)
        inverse_cap, eir = rating.convert_rating(mode, indoor, outdoor, wetbulb)

        terminal_list = _find_idf_object(idf, "ZoneTerminalUnitList", obj["Zone Terminal Unit List Name"])
        terminals = {}
        fan_power = fan_heat = 0.0
        gas = obj["Fuel Type"] in ("NaturalGas", "Propane")
        for _, key in _numbered(terminal_list, "Zone Terminal Unit Name {}"):
            terminal = _find_idf_object(idf, "ZoneHVAC:TerminalUnit:VariableRefrigerantFlow", key)
            coil = _find_idf_object(idf, _field(terminal, mode+" Coil Object Type"),
                                   _field(terminal, mode+" Coil Object Name"))
            if coil is None:
                continue
            field = "Gross Rated Heating Capacity" if mode == "Heating" else "Gross Rated Total Cooling Capacity"
            q = _field(coil, field)
            if _auto(q):
                q = EnergyPlusAirflowSizer._component_size(sizing, coil, field, "W")
            if gas:
                if not _positive(q):
                    warnings.warn(f"VRF rating correction skipped: missing {mode} terminal capacity for {key}.")
                    return capacities, cops
                terminals[key] = q
            fan = _find_idf_object(idf, _field(terminal, "Supply Air Fan Object Type"),
                                  _field(terminal, "Supply Air Fan Object Name"))
            if fan is None or fan.idd.name != "Fan:OnOff" or fan["End-Use Subcategory"] not in (
                "EPS_DX_INDOOR", "EPS_HEATING", "EPS_COOLING",
            ):
                continue
            # Exclude separately modeled AHU duct/outdoor-air fans.
            flow = terminal[mode+" Supply Air Flow Rate"]
            if _auto(flow):
                flow = EnergyPlusAirflowSizer._component_size(sizing, terminal, mode+" Supply Air Flow Rate", "m3/s")
            if not _positive(flow):
                warnings.warn(f"VRF rating correction skipped: missing {mode} indoor fan flow for {key}.")
                return capacities, cops
            power = flow * fan["Pressure Rise"] / fan["Fan Total Efficiency"]
            motor = fan["Motor Efficiency"]
            fan_power += power
            fan_heat += power * (motor + (1-motor)*_field(fan, "Motor In Airstream Fraction", 1))

        if gas and not terminals:
            return capacities, cops
        # GHP catalogue central-50% outdoor auxiliary / rated thermal capacity:
        # cooling 2.538%, heating 2.446% (22 exact models); rounded to 2.5%.
        # https://cleanfive1.godohosting.com/seil/cadalog/20130411.pdf
        # https://images.samsung.com/is/content/samsung/p5/sec/business/business-insights/SP00-0-0.pdf
        corrected_q, corrected_cop = [], []
        outdoor_aux = 0.0
        for original, q, cop in zip(capacities, resolved, cops):
            if q <= 0:
                continue
            share = q / sum(resolved)
            p_fan, h_fan = fan_power * share, fan_heat * share
            # Fixed input means certificate net capacity; Auto was already sized gross.
            net = q / inverse_cap - sign*h_fan if original is None else q / inverse_cap
            gross = net + sign*h_fan
            aux = 0.025 * net if gas else 0.0
            p = net * eir / cop - p_fan - aux
            if not all(_positive(x) for x in (net, gross, p)):
                raise ValueError(f"Inconsistent net VRF rating: {name} ({mode}).")
            corrected_q.append(gross * inverse_cap)
            corrected_cop.append(gross * eir / p)
            outdoor_aux += aux

        if not autosized:
            obj[capacity_field] = sum(corrected_q)
        obj[f"Gross Rated {mode} COP"] = sum(corrected_q) / sum(q/cop for q,cop in zip(corrected_q, corrected_cop))
        if gas:
            # One native On Parasitic [W] field serves both modes. Average the
            # available mode values for dual-mode terminals; use the sole mode
            # for single-mode terminals. Native EP multiplies by coil runtime.
            # https://github.com/NatLabRockies/EnergyPlus/blob/v26.2.0/src/EnergyPlus/HVACVariableRefrigerantFlow.cc#L8980-L9025
            for key, q in terminals.items():
                auxiliaries.setdefault(key, []).append(0.5*outdoor_aux*q/sum(terminals.values()))
        return corrected_q, corrected_cop

    def apply_part_load_curves(self, idf:IDF, sizing:dict|None=None) -> None:

        for group in self.idf_get_groups():
            combine = any(sum(getattr(s, mode+"_capacity") != 0 for s in group.systems)>1
                          for mode in ("heating","cooling"))
            auxiliaries = {}
            source = group.systems[0]
            obj = next(o for o in idf[source.idf_objtypename] if o["Heat Pump Name"] == source.idf_get_objname(group,0))
            minimum_plr = _field(obj, "Minimum Heat Pump Part-Load Ratio", 0.15)
            curves = []
            for mode, capacity_field in (
                ("Heating", "Gross Rated Heating Capacity"),
                ("Cooling", "Gross Rated Total Cooling Capacity"),
            ):
                members = [(getattr(s,mode.lower()+"_capacity"), getattr(s,mode.lower()+"_cop"))
                           for s in group.systems if getattr(s,mode.lower()+"_capacity") != 0]
                if not members:
                    continue
                capacities,cops = map(list,zip(*members))
                capacities,cops = self.correct_ratings(
                    idf, group, obj, mode, capacity_field, capacities, cops, sizing, auxiliaries,
                )
                if not combine:
                    continue
                # All Autosize members have equal shares, independent of total design capacity.
                # In mixed groups the Q2 capacity sizing already preserves fixed members;
                # the remaining installed capacity is shared equally by Autosize members.
                if all(q is None for q in capacities):
                    capacities = [1.0]*len(capacities)
                elif None in capacities:
                    total = obj[capacity_field]
                    if not _positive(total):
                        break
                    auto = max(0.0, (total - sum(q for q in capacities if q is not None))/capacities.count(None))
                    capacities = [auto if q is None else q for q in capacities]
                capacities,cops = map(list,zip(*[(q,cop) for q,cop in zip(capacities,cops) if q>0]))
                eir_field = f"{mode} Energy Input Ratio Modifier Function of Low Part-Load Ratio Curve Name"
                plf_field = f"{mode} Part-Load Fraction Correlation Curve Name"
                eir = idf["Curve:Cubic"][obj[eir_field]]
                plf = idf["Curve:Linear"][obj[plf_field]]
                plrs, modifiers = self.combine_part_load_curve(capacities,cops,eir,plf,minimum_plr)
                name = eir["Name"] + ":Combined"
                curves.append((eir_field, name, plrs, modifiers))
            else:
                # The table incorporates each unit's own cycling loss, so EP must
                # not impose a second minimum PLR / cycling penalty on the group.
                # EP 26.2 checks one independent dimension, including Table:Lookup.
                # https://bigladdersoftware.com/epx/docs/26-2/input-output-reference/group-performance-curves.html
                # https://github.com/NatLabRockies/EnergyPlus/blob/v26.2.0/src/EnergyPlus/HVACVariableRefrigerantFlow.cc#L1743-L1754
                for field,name,plrs,modifiers in curves:
                    idf.append(
                        IdfObject("Table:IndependentVariable",[name+":PLR","Linear","Constant",0,1,None,"Dimensionless",None,None,None,*plrs]),
                        IdfObject("Table:IndependentVariableList",[name+":Variables",name+":PLR"]),
                        IdfObject("Table:Lookup",[name,name+":Variables","None",None,0,None,"Dimensionless",None,None,None,*modifiers]),
                    )
                    obj[field] = name
                if curves:
                    obj["Minimum Heat Pump Part-Load Ratio"] = 0
            for key, powers in auxiliaries.items():
                terminal = _find_idf_object(idf, "ZoneHVAC:TerminalUnit:VariableRefrigerantFlow", key)
                terminal["Zone Terminal Unit On Parasitic Electric Energy Use"] = sum(powers) / len(powers)
            if obj["Fuel Type"] == "Electricity":
                curve = idf["Curve:Biquadratic"][
                    obj["Defrost Energy Input Ratio Modifier Function of Temperature Curve Name"]
                ]
                factor = 0.5 if (
                    obj["Minimum Heat Pump Part-Load Ratio"] == 0
                    and sum(s.heating_capacity != 0 for s in group.systems) > 1
                ) else 1.0
                curve["Coefficient1 Constant"] = factor / obj["Gross Rated Heating COP"]

    @staticmethod
    def add_operating_limit_controls(idf:IDF) -> None:
        # EP 26.2 HVACVariableRefrigerantFlow.cc: mode selection can use
        # remaining zone load after preceding ventilation equipment.
        # https://github.com/NatLabRockies/EnergyPlus/blob/v26.2.0/src/EnergyPlus/HVACVariableRefrigerantFlow.cc#L10609-L10616
        # Preserve the outdoor unit's existing operating limits, while
        # preventing the unavailable coil from requesting that mode.
        objects = []
        gates = {}
        program = ["EPS_VRF_GATE_CONTROL"]
        for source in idf["AirConditioner:VariableRefrigerantFlow"]:
            if source["Condenser Type"] != "AirCooled":
                continue
            terminal_list = idf["ZoneTerminalUnitList"][lambda obj: obj["Zone Terminal Unit List Name"] == source["Zone Terminal Unit List Name"]][0]
            for field, name in terminal_list.items():
                if not field.startswith("Zone Terminal Unit Name ") or not name:
                    continue
                terminal = idf["ZoneHVAC:TerminalUnit:VariableRefrigerantFlow"][lambda obj: obj["Zone Terminal Unit Name"] == name][0]
                for mode, schedule_field in (
                    ("Cooling", "Availability Schedule Name"),
                    ("Heating", "Availability Schedule"),
                ):
                    coil_name = terminal[f"{mode} Coil Object Name"]
                    if not coil_name:
                        continue
                    coil = idf[terminal[f"{mode} Coil Object Type"]][coil_name]
                    schedule = coil[schedule_field] or "ALLON"
                    if schedule == "ALLOFF":
                        continue
                    low = source[f"Minimum Condenser Inlet Node Temperature in {mode} Mode"]
                    high = source[f"Maximum Condenser Inlet Node Temperature in {mode} Mode"]
                    key = (schedule, low, high)
                    if key not in gates:
                        gate = f"EPS_VRF_GATE_{len(gates)+1}"
                        gates[key] = gate
                        objects.extend([
                            IdfObject("Schedule:Constant", [gate, None, 1]),
                            IdfObject("EnergyManagementSystem:Sensor", [
                                f"{gate}_ORIG", schedule, "Schedule Value",
                            ]),
                            IdfObject("EnergyManagementSystem:Actuator", [
                                f"{gate}_ACT", gate, "Schedule:Constant", "Schedule Value",
                            ]),
                        ])
                        program.extend([
                            f"SET {gate}_ACT = {gate}_ORIG",
                            f"IF EPS_VRF_GATE_OAT < {low} || EPS_VRF_GATE_OAT > {high}",
                            f"SET {gate}_ACT = 0",
                            "ENDIF",
                        ])
                    coil[schedule_field] = gates[key]

        if gates:
            idf.append(
                IdfObject("EnergyManagementSystem:Sensor", [
                    "EPS_VRF_GATE_OAT", "Environment", "Site Outdoor Air Drybulb Temperature",
                ]),
                *objects,
                IdfObject("EnergyManagementSystem:Program", program),
                IdfObject("EnergyManagementSystem:ProgramCallingManager", [
                    "EPS_VRF_GATE_MANAGER", "BeginZoneTimestepBeforeInitHeatBalance",
                    "EPS_VRF_GATE_CONTROL",
                ]),
            )
    
    def to_idf_object(self) -> list[IdfObject]:

        idf_objects = []
        for group in self.idf_get_groups():
            systems = group.systems
            heatpump = systems[0]

            if len(systems) > 1:
                heatpump = copy(heatpump)
                heatpump.heating_capacity, heatpump.heating_cop = self._get_capacity_and_cop(
                    [system.heating_capacity for system in systems],
                    [system.heating_cop for system in systems],
                )
                heatpump.cooling_capacity, heatpump.cooling_cop = self._get_capacity_and_cop(
                    [system.cooling_capacity for system in systems],
                    [system.cooling_cop for system in systems],
                )

            idf_objects.append(
                IdfObject("ZoneTerminalUnitList",{
                    "Zone Terminal Unit List Name": group.idf_terminalunitlistname,
                })
            )
            idf_objects.extend(heatpump.to_idf_main_object(group, 0))

        return idf_objects

# ---------------------------------------------------------------------------- #
#                                SUPPLY SYSTEMS                                #
# ---------------------------------------------------------------------------- #


class SupplySystemToIdfPostProcessor(ABC):
    
    @final
    def __init__(self,
        supply:SupplySystem|DomesticHotWater|EnergyRecoveryVentilator,
        zone  :Zone        ,
        ) -> None:
        
        self.zone   = zone
        self.supply = supply
    
    @property
    def source(self) -> SourceSystem|SourceGroup:
        return self.supply.source
    
    @abstractmethod
    def run(self, idf:IDF) -> None: ...
    
    
    
class DemandBranchAppender(SupplySystemToIdfPostProcessor):
    
    @staticmethod
    def count_current_branches_connector(splitter_or_mixer:IdfObject) -> int:
        
        # count all populated fields
        not_none_items = len({k:v for k,v in splitter_or_mixer.items() if v is not None})
        
        # exclude its name and inlet(splitter)/outlet(mixer) name
        FIXED_NONBRANCH_ITEMS = 2
        
        return not_none_items - FIXED_NONBRANCH_ITEMS
    
    @staticmethod
    def count_current_branches_branchlist(branchlist:IdfObject) -> int:
        
        # count all populated fields
        not_none_items = len({k:v for k,v in branchlist.items() if v is not None})
        
        # exclude its name 
        FIXED_NONBRANCH_ITEMS = 1
        
        return not_none_items - FIXED_NONBRANCH_ITEMS
    
    def append_to_splitter(self, idf:IDF) -> None:
        
        # find target splitter
        target_splitter = idf["Connector:Splitter"][self.source.idf_demandsplittername]
        num_current_branches = self.count_current_branches_connector(target_splitter)
        
        # append
        target_splitter[f"Outlet Branch {num_current_branches+1} Name"] = self.supply.idf_get_demandbranchname(self.zone)

        return
    
    def append_to_mixer(self, idf:IDF) -> None:
        
        # find target mixer
        target_mixer = idf["Connector:Mixer"][self.source.idf_demandmixername]
        num_current_branches = self.count_current_branches_connector(target_mixer)
        
        # append
        target_mixer[f"Inlet Branch {num_current_branches+1} Name"] = self.supply.idf_get_demandbranchname(self.zone)      
        
        return

    def append_to_branchlist(self, idf:IDF) -> None:
        
        # find target branchlist
        target_branchlist = idf["BranchList"][self.source.idf_demandbranchlistname]
        num_current_branches = self.count_current_branches_branchlist(target_branchlist)
        
        # append
        lastbranch = target_branchlist[f"Branch {num_current_branches} Name"]
        target_branchlist[f"Branch {num_current_branches} Name"] = self.supply.idf_get_demandbranchname(self.zone)
        target_branchlist[f"Branch {num_current_branches+1} Name"] = lastbranch
        
        return
    
    def run(self, idf:IDF) -> None:
        
        # connectors
        self.append_to_splitter(idf)
        self.append_to_mixer(idf)
        
        # branchlist
        self.append_to_branchlist(idf)
        
        return


class EquipmentListAppender(SupplySystemToIdfPostProcessor):
    
    @staticmethod
    def count_current_equipments(equiplist:IdfObject) -> int:
        
        for idx in range(1, 1000):
            
            if equiplist[f"Zone Equipment {idx} Name"] is None:
                return idx-1
        
    def run(self, idf:IDF) -> None:
        
        # find target equipment list
        target_equiplist = idf["ZoneHVAC:EquipmentList"][self.zone.idf_equipmentlistname]
        num_current_equips = self.count_current_equipments(target_equiplist)
        
        # append
        target_equiplist.update({
            f"Zone Equipment {num_current_equips+1} Object Type": self.supply.idf_objtypename,
            f"Zone Equipment {num_current_equips+1} Name"       : self.supply.idf_get_objname(self.zone),
            f"Zone Equipment {num_current_equips+1} Cooling Sequence"           : num_current_equips+1,
            f"Zone Equipment {num_current_equips+1} Heating or No-Load Sequence": num_current_equips+1, 
        })
        
        return


class ZoneAirNodeAppender(SupplySystemToIdfPostProcessor):
    
    @staticmethod
    def ensure_nodelist_existence(idf:IDF, zone:Zone) -> None:
        
        # ensure that the inlet node list exists
        if zone.idf_airinletnodelistname not in idf["NodeList"].names:
            # create nodelist
            idf["NodeList"].append([zone.idf_airinletnodelistname])
            # add nodelist to the zone connection
            target_connection = idf["ZoneHVAC:EquipmentConnections"][lambda obj: obj["Zone Name"] == zone.name][0]
            target_connection["Zone Air Inlet Node or NodeList Name"] = zone.idf_airinletnodelistname
            
        # ensure that the exhaust node list exists
        if zone.idf_airexhaustnodelistname not in idf["NodeList"].names:
            # create nodelist
            idf["NodeList"].append([zone.idf_airexhaustnodelistname])
            # add nodelist to the zone connection
            target_connection = idf["ZoneHVAC:EquipmentConnections"][lambda obj: obj["Zone Name"] == zone.name][0]
            target_connection["Zone Air Exhaust Node or NodeList Name"] = zone.idf_airexhaustnodelistname
            
        return
    
    @staticmethod
    def count_current_nodes(nodelist:IdfObject) -> int:
        
        # count all populated fields
        not_none_items = len({k:v for k,v in nodelist.items() if v is not None})
        
        # exclude its name 
        FIXED_NONBRANCH_ITEMS = 1
        
        return not_none_items - FIXED_NONBRANCH_ITEMS
    
    def run(self, idf:IDF) -> None:
        
        # create nodelist and connect to zone if not yet
        ZoneAirNodeAppender.ensure_nodelist_existence(idf, self.zone)
        
        # add air outlet node to the zone inlet nodelist
        target_nodelist = idf["NodeList"][self.zone.idf_airinletnodelistname]
        num_current_inletnodes = ZoneAirNodeAppender.count_current_nodes(target_nodelist)
        target_nodelist[f"Node {num_current_inletnodes+1} Name"] = self.supply.idf_get_airoutletnodename(self.zone)
        
        # add air inlet node to the zone exhaust nodelist
        target_nodelist = idf["NodeList"][self.zone.idf_airexhaustnodelistname]
        num_current_inletnodes = ZoneAirNodeAppender.count_current_nodes(target_nodelist)
        target_nodelist[f"Node {num_current_inletnodes+1} Name"] = self.supply.idf_get_airinletnodename(self.zone) 
        
        return

class PrimaryAirSystemAppender(SupplySystemToIdfPostProcessor):
    """Connect the primary air system before registering the zone terminal."""

    @staticmethod
    def append_node(
        idf:IDF,
        connection:IdfObject,
        field:str,
        default_list_name:str,
        node_name:str,
        ) -> None:

        old_name = connection[field]
        if old_name and old_name in idf["NodeList"].names:
            nodes = idf["NodeList"][old_name]
        else:
            if default_list_name not in idf["NodeList"].names:
                idf["NodeList"].append([default_list_name])
            nodes = idf["NodeList"][default_list_name]
            if old_name:
                nodes["Node 1 Name"] = old_name
            connection[field] = default_list_name
        names = [value for key, value in nodes.items() if key != "Name" and value]
        if node_name.casefold() not in {str(name).casefold() for name in names}:
            nodes[f"Node {len(names) + 1} Name"] = node_name

    def run(self, idf:IDF) -> None:

        objname = self.supply.idf_get_primaryairobjname(self.zone)
        connection = idf["ZoneHVAC:EquipmentConnections"][
            lambda obj: obj["Zone Name"] == self.zone.name
        ][0]
        # Connect the terminal outlet and the mixer secondary inlet to the zone.
        self.append_node(
            idf, connection, "Zone Air Inlet Node or NodeList Name",
            self.zone.idf_airinletnodelistname,
            self.supply.idf_get_airoutletnodename(self.zone),
        )
        self.append_node(
            idf, connection, "Zone Air Exhaust Node or NodeList Name",
            self.zone.idf_airexhaustnodelistname, f"{objname} SecondaryInlet",
        )
        self.append_node(
            idf, connection, "Zone Return Air Node or NodeList Name",
            f"{self.zone.name} Air ReturnNode List", f"{objname} ZoneReturn",
        )

        equipment = idf["ZoneHVAC:EquipmentList"][self.zone.idf_equipmentlistname]
        count = EquipmentListAppender.count_current_equipments(equipment)
        equipment_names = [
            equipment[f"Zone Equipment {i} Name"]
            for i in range(1, count + 1)
        ]
        if f"{objname} ADU" not in equipment_names:
            index = count + 1
            equipment.update({
                f"Zone Equipment {index} Object Type": "ZoneHVAC:AirDistributionUnit",
                f"Zone Equipment {index} Name": f"{objname} ADU",
                f"Zone Equipment {index} Cooling Sequence": index,
                f"Zone Equipment {index} Heating or No-Load Sequence": index,
            })

class ZoneTerminalUnitAppender(SupplySystemToIdfPostProcessor):
    
    @staticmethod
    def count_current_units(nodelist:IdfObject) -> int:
        
        # count all populated fields
        not_none_items = len({k:v for k,v in nodelist.items() if v is not None})
        
        # exclude its name 
        FIXED_NONBRANCH_ITEMS = 1
        
        return not_none_items - FIXED_NONBRANCH_ITEMS
    
    def run(self, idf:IDF) -> None:
        
        # find target terminal unit list
        target_unitlist = idf["ZoneTerminalUnitList"][lambda obj: obj["Zone Terminal Unit List Name"] == self.source.idf_terminalunitlistname][0]
        num_current_units = ZoneTerminalUnitAppender.count_current_units(target_unitlist)
        
        # append
        target_unitlist[f"Zone Terminal Unit Name {num_current_units+1}"] = self.supply.idf_get_objname(self.zone)
        
        return

class SequentialLoadFractionController(
    SupplySystemToIdfPostProcessor
):

    @staticmethod
    def find_target_equipment_number(
        equipmentlist: IdfObject,
        objname: str,
    ) -> int:

        for index in range(1, 1000):

            if (
                equipmentlist[
                    f"Zone Equipment {index} Name"
                ]
                == objname
            ):
                return index

            if (
                equipmentlist[
                    f"Zone Equipment {index} Name"
                ]
                is None
            ):
                raise ValueError(
                    f"Cannot find {objname!r} in "
                    f"{equipmentlist['Name']!r}."
                )

        raise ValueError(
            f"Too many equipment entries in "
            f"{equipmentlist['Name']!r}."
        )

    @staticmethod
    def _as_fraction_availability(
        schedule: Schedule | None,
    ) -> Schedule:

        if schedule is None:
            return Schedule.from_constant(
                None,
                1,
            )

        return schedule.astype(
            ScheduleType.REAL
        )

    def _get_mode_fractions(
        self,
        mode: str,
    ) -> dict[int, Schedule]:

        match mode:
            case "heating":
                capability = "heatable"

            case "cooling":
                capability = "coolable"

            case _:
                raise ValueError(
                    f"Invalid HVAC mode: {mode!r}."
                )

        active_items = [
            (
                system,
                self._as_fraction_availability(
                    availability
                ),
            )
            for system, availability
            in zip(
                self.supply.systems,
                self.supply.availabilities,
            )
            if getattr(system, capability)
        ]

        if len(active_items) == 0:
            return {}

        # 단일 설비는 항상 남은 부하의 100% 담당
        if len(active_items) == 1:
            system, _ = active_items[0]

            fraction = Schedule.from_constant(
                None,
                1,
            )
            fraction.name = (
                f"{mode}_fraction_for_"
                f"{system.idf_get_objname(self.zone)}"
            )

            return {
                id(system): fraction,
            }

        remaining = sum(
            (
                availability
                for _, availability
                in active_items
            ),
            start=Schedule.from_constant(
                None,
                0,
            ),
        )

        fractions = {}

        for system, availability in active_items:

            fraction = availability * (
                1 / (remaining + 1.0e-10)
            )

            fraction.name = (
                f"{mode}_fraction_for_"
                f"{system.idf_get_objname(self.zone)}"
            )

            fractions[id(system)] = fraction

            remaining -= availability

        return fractions

    def run(
        self,
        idf: IDF,
    ) -> None:

        equipment_list = (
            idf["ZoneHVAC:EquipmentList"][
                self.zone.idf_equipmentlistname
            ]
        )

        heating_fractions = (
            self._get_mode_fractions(
                "heating"
            )
        )

        cooling_fractions = (
            self._get_mode_fractions(
                "cooling"
            )
        )

        for schedule in (
            *heating_fractions.values(),
            *cooling_fractions.values(),
        ):
            idf.append(
                schedule.to_idf_object()
            )

        for system in self.supply.systems:

            equipment_number = (
                self.find_target_equipment_number(
                    equipment_list,
                    system.idf_get_objname(
                        self.zone
                    ),
                )
            )

            heating_fraction = (
                heating_fractions.get(
                    id(system)
                )
            )

            cooling_fraction = (
                cooling_fractions.get(
                    id(system)
                )
            )

            equipment_list[
                f"Zone Equipment "
                f"{equipment_number} "
                "Sequential Heating Fraction "
                "Schedule Name"
            ] = (
                heating_fraction.name
                if heating_fraction is not None
                else "ALLOFF"
            )

            equipment_list[
                f"Zone Equipment "
                f"{equipment_number} "
                "Sequential Cooling Fraction "
                "Schedule Name"
            ] = (
                cooling_fraction.name
                if cooling_fraction is not None
                else "ALLOFF"
            )


class RadiantFloorConstructionAppender(SupplySystemToIdfPostProcessor):
    
    def run(self, idf:IDF) -> None:

        target_surfaces = self.supply.get_target_surfaces(self.zone)
        target_construction_names = [
            f"{surf.construction.name}:for:{surf.name}"
            for surf in target_surfaces
        ]

        target_adjacent_surfaces = [
            surf.adjacent
            for surf in target_surfaces
            if surf.adjacent is not None
        ]
        target_adjacent_construction_names = [
            f"{surf.construction.name}:for:{surf.name}"
            for surf in target_adjacent_surfaces
        ]

        # EP CTF internal-source constructions are sensitive to high diffusivity.
        # https://github.com/NREL/EnergyPlus/blob/v26.2.0/src/EnergyPlus/Construction.cc
        # Retain resistance for negligible-capacity layers (J/m2-K).
        MAX_NO_MASS_HEAT_CAPACITY = 100
        no_mass_names = {
            layer.idf_layer_name: f"NoMass:{layer.idf_layer_name}"
            for surf in target_surfaces + target_adjacent_surfaces
            for layer in surf.construction.layers
            if layer.heat_capacity <= MAX_NO_MASS_HEAT_CAPACITY
        }
        for name, no_mass_name in no_mass_names.items():
            material = idf["Material"][name]
            idf.append(IdfObject("Material:NoMass", [
                no_mass_name,
                material["Roughness"],
                max(0.001, material["Thickness"] / material["Conductivity"]),
                material["Thermal Absorptance"],
                material["Solar Absorptance"],
                material["Visible Absorptance"],
            ]))

        for idfobj in idf["Construction"]:

            if idfobj["Name"] in target_construction_names:

                cur_layers = len([field for field in idfobj.values() if field is not None]) - 1
                for n in range(1, cur_layers + 1):
                    idfobj[n] = no_mass_names.get(idfobj[n], idfobj[n])
                idfobj[cur_layers+1] = self.supply.idf_get_lowerlayername(self.zone)
                idfobj[cur_layers+2] = self.supply.idf_get_upperlayername(self.zone)

            if idfobj["Name"] in target_adjacent_construction_names:

                cur_layers = len([field for field in idfobj.values() if field is not None]) - 1
                for n, material_name in zip(range(3, 3+cur_layers), [
                    field for field
                    in list(idfobj.values())[1:]
                    if field is not None
                ]):
                    idfobj[n] = no_mass_names.get(material_name, material_name)
                idfobj[1] = self.supply.idf_get_upperlayername(self.zone)
                idfobj[2] = self.supply.idf_get_lowerlayername(self.zone)

        return

class SupplySystem(ABC):

    @property
    def provides_outdoor_air(self) -> bool:
        return False
    
    """ idf-related naming rules
    """
    
    @property
    @abstractmethod
    def idf_objtypename(self) -> str: ...
    
    def idf_get_objname(self, zone:Zone) -> str:
        return f"{type(self).__name__}_named_{self.name}_for_{zone.name}"
    
    def idf_get_demandbranchname(self, zone:Zone) -> str:
        return f"{self.source.idf_loopname} Demand Main_{self.idf_get_objname(zone)}_for_{zone.name}"

    def idf_get_airinletnodename(self, zone:Zone) -> str:
        return f"{self.idf_get_objname(zone)} Air InletNode"
    
    def idf_get_airoutletnodename(self, zone:Zone) -> str:
        return f"{self.idf_get_objname(zone)} Air OutletNode"
    
    """ idf-conversion-related
    """
    
    def idf_get_airflow_rate(self,
        zone:Zone,
        outdoor_airflow_rate:int|float=0,
        airflow_fraction:float=1.0,
        *,
        airflow_rate:int|float|None=None,
        ) -> float|str:

        outdoor_flow = outdoor_airflow_rate

        if (
            isinstance(outdoor_flow, bool)
            or not isinstance(outdoor_flow, (int, float))
            or not math.isfinite(outdoor_flow)
            or outdoor_flow < 0
        ):
            raise ValueError("Resolved outdoor airflow must be finite and nonnegative.")

        if not 0 < airflow_fraction <= 1:
            raise ValueError("airflow_fraction must be in (0, 1].")

        if airflow_rate is None:
            return "autosize"

        supply_flow = airflow_rate * airflow_fraction
        if outdoor_flow > supply_flow:
            raise ValueError(
                f"Outdoor airflow for {self.name!r} in {zone.name!r} "
                f"({outdoor_flow}) exceeds supply airflow ({supply_flow})."
            )
        return float(supply_flow)
    
    @abstractmethod
    def to_idf_object(self,
        zone       :Zone,
        for_heating:bool,
        for_cooling:bool,
        ) -> tuple[list[IdfObject], list[SupplySystemToIdfPostProcessor]]: ...
  
  
class SupplyGroup:
    
    def __init__(
        self,
        systems: list[SupplySystem],
        *,
        availabilities: list[Schedule | None] | None = None,
        ) -> None:

        if not systems:
            raise ValueError(
                "SupplyGroup requires at least one system."
            )

        if not all(isinstance(system, SupplySystem) for system in systems):
            raise TypeError(
                "All systems must be SupplySystem instances."
                )

        if (availabilities is not None) and (len(availabilities) != len(systems)):
            raise ValueError(
                "The number of availabilities must "
                "match the number of systems."
            )

        if any((not system.heatable and not system.coolable) for system in systems):
            raise ValueError(
                "Every supply system must support "
                "heating or cooling."
                )

        self.systems = tuple(systems)

        self.availabilities = (
            (None,) * len(self.systems)
            if availabilities is None
            else tuple(availabilities)
        )
    
    @property
    def heating_systems(
        self,
    ) -> tuple[SupplySystem, ...]:

        return tuple(
            system
            for system in self.systems
            if system.heatable
        )

    @property
    def cooling_systems(
        self,
    ) -> tuple[SupplySystem, ...]:

        return tuple(
            system
            for system in self.systems
            if system.coolable
        )

    @property
    def heatable(self) -> bool:
        return bool(self.heating_systems)

    @property
    def coolable(self) -> bool:
        return bool(self.cooling_systems)
    
    @property
    def has_air_handling_unit(self) -> bool:
        return any(system.provides_outdoor_air for system in self.systems)

    @property
    def sources(
        self,
        ) -> tuple[SourceSystem|SourceGroup, ...]:

        unique_sources = []

        for system in self.systems:
            source = system.source

            if source is None:
                continue

            if not any(source is existing for existing in unique_sources):
                unique_sources.append(source)

        return tuple(unique_sources)
    
    """ idf-related
    """

    def idf_get_ventilation_schedules(self, zone:Zone) -> tuple[Schedule, Schedule]:

        prefix = f"AHUVent_for_{zone.name}"
        occupant = zone.profile.occupant
        if occupant is None:
            maximum_density = 0
        else:
            if not isinstance(occupant, Schedule):
                raise TypeError("AHU occupant profile must be a Schedule or None.")
            maximum_density = occupant.max
            minimum_density = occupant.min
            if (
                not math.isfinite(maximum_density)
                or not math.isfinite(minimum_density)
                or minimum_density < 0
            ):
                raise ValueError("AHU occupant schedule must be finite and nonnegative.")

        if maximum_density == 0:
            fan_availability = Schedule.from_constant(
                f"{prefix}_FanAvailability", 0, type=ScheduleType.ONOFF,
            )
            outdoor_air_fraction = Schedule.from_constant(
                f"{prefix}_OutdoorAirFraction", 0, type=ScheduleType.FRACTION,
            )
        else:
            fan_availability = occupant > 0
            fan_availability.name = f"{prefix}_FanAvailability"
            outdoor_air_fraction = (occupant / maximum_density).astype(ScheduleType.FRACTION)
            outdoor_air_fraction.name = f"{prefix}_OutdoorAirFraction"
            
        return fan_availability, outdoor_air_fraction

    def to_idf_object(
        self,
        zone:Zone,
        ) -> tuple[list[IdfObject], list[SupplySystemToIdfPostProcessor]]:

        idf_objects = []
        postprocessors = []
        idf_systems = []
        idf_availabilities = []
        ahu_count = sum(
            system.provides_outdoor_air
            for system in self.systems
        )
        if ahu_count:
            fan_availability, outdoor_air_fraction = self.idf_get_ventilation_schedules(zone)
            idf_objects.extend([
                fan_availability.to_idf_object(),
                outdoor_air_fraction.to_idf_object(),
            ])
        for system, availability in zip(self.systems, self.availabilities):
            units = (
                system.idf_get_units()
                if isinstance(system, (DXIndoorUnit, RefrigerantAirHandlingUnit))
                else [system]
            )
            for unit in units:
                kwargs = {}
                if system.provides_outdoor_air:
                    # Share ventilation among original AHUs, then among any
                    # fuel-specific terminals of that AHU. Each original AHU
                    # retains its own supply airflow and its own fan.
                    kwargs = {
                        "outdoor_airflow_rate": (
                            zone.design_ventilation_flow / ahu_count / len(units)
                        ),
                        "fan_availability": fan_availability,
                        "outdoor_air_fraction": outdoor_air_fraction,
                        "airflow_fraction": 1.0 / len(units),
                    }
                objects, processors = unit.to_idf_object(
                    zone,
                    for_heating=unit.heatable,
                    for_cooling=unit.coolable,
                    availability=availability,
                    **kwargs,
                )
                idf_objects.extend(objects)
                postprocessors.extend(processors)
                idf_systems.append(unit)
                idf_availabilities.append(availability)
            if availability is not None:
                idf_objects.append(availability.to_idf_object())

        idf_supply = self
        if len(idf_systems) > len(self.systems):
            idf_supply = SupplyGroup(idf_systems, availabilities=idf_availabilities)
        postprocessors.append(SequentialLoadFractionController(idf_supply, zone))
        
        return idf_objects, postprocessors
    
def _configure_vrf_coils(
    components:list[IdfObject],
    *,
    for_heating:bool,
    for_cooling:bool,
    ) -> list[IdfObject]:
    # E+ 26.2 ZoneHVAC:TerminalUnit:VariableRefrigerantFlow supports
    # either a single DX coil or both coils.
    # https://bigladdersoftware.com/epx/docs/26-2/input-output-reference/group-zone-forced-air-units.html
    if for_heating and for_cooling:
        return components
    if not for_heating and not for_cooling:
        raise ValueError("A VRF terminal must support heating or cooling.")

    heating = next(obj for obj in components if obj.idd.name == "Coil:Heating:DX:VariableRefrigerantFlow")
    cooling = next(obj for obj in components if obj.idd.name == "Coil:Cooling:DX:VariableRefrigerantFlow")
    if not for_heating:
        cooling["Coil Air Outlet Node"] = heating["Coil Air Outlet Node"]
        return [obj for obj in components if obj is not heating]

    heating["Coil Air Inlet Node"] = cooling["Coil Air Inlet Node"]
    return [obj for obj in components if obj is not cooling]

class DXIndoorUnit(SupplySystem):
    
    def __init__(self,
        name,
        source:SourceSystem|SourceGroup,
        *,
        fan_efficiency   = 0.7, # - 
        fan_pressure     = 100, # Pa
        motor_efficiency = 0.9, # - 
        ) -> None:

        # user properties
        self.name = name
        
        # fundamental properties
        self.source = source
        
        # additional properties
        self.fan_efficiency   = fan_efficiency
        self.fan_pressure     = fan_pressure
        self.motor_efficiency = motor_efficiency
    
    @property
    def heatable(self) -> bool:
        return self.source.heatable

    @property
    def coolable(self) -> bool:
        return self.source.coolable
    
    """ idf-related
    """
    
    @property
    def idf_objtypename(self) -> str:
        return "ZoneHVAC:TerminalUnit:VariableRefrigerantFlow"

    def idf_get_units(self) -> list[DXIndoorUnit]:

        if not isinstance(self.source, RefrigerantSourceGroup):
            return [self]

        groups = self.source.idf_get_groups()
        if len(groups) == 1:
            return [self]

        units = []
        for group in groups:
            unit = copy(self)
            unit.name = f"{self.name}:{group.systems[0].fuel.value}"
            unit.source = group
            units.append(unit)

        return units

    def to_idf_object(self,
        zone       :Zone,
        for_heating:bool,
        for_cooling:bool,
        availability:None|Schedule=None,
        ) -> tuple[list[IdfObject], list[SupplySystemToIdfPostProcessor]]:
        
        units = self.idf_get_units()
        if len(units) > 1:
            indoor_objects = []
            postprocessors = []
            for unit in units:
                objects, processors = unit.to_idf_object(
                    zone,
                    for_heating=for_heating and unit.heatable,
                    for_cooling=for_cooling and unit.coolable,
                    availability=availability,
                )
                indoor_objects.extend(objects)
                postprocessors.extend(processors)

            return indoor_objects, postprocessors
        
        if availability is None:
            availability = zone.profile.hvac_availability
        
        supply_flow = self.idf_get_airflow_rate(zone)
        
        curve_obj = [
            IdfObject("Curve:Cubic", [
                f"Curve_for_{self.idf_get_objname(zone)}:HeatingCapaTemp",
                -3.90708928E-01, 2.61815024E-01, -1.30431603E-02, 1.78131746E-04,
                0.0, 50, 0.5, 1.5, "Temperature", "Dimensionless",
            ]),
            IdfObject("Curve:Linear", [
                f"Curve_for_{self.idf_get_objname(zone)}:HeatingCapaFlow",
                0.8, 0.2, 0.0, 1.5
            ]),
            IdfObject("Curve:Cubic", [
                f"Curve_for_{self.idf_get_objname(zone)}:CoolingCapaTemp",
                5.04547274E-01, 2.88891279E-02, -1.08194187E-05, 1.01359395E-05,
                0.0, 50, 0.5, 1.5, "Temperature", "Dimensionless",
            ]),
            IdfObject("Curve:Linear", [
                f"Curve_for_{self.idf_get_objname(zone)}:CoolingCapaFlow",
                0.8, 0.2, 0.0, 1.5
            ]),
        ]
        
        component_obj = [
            IdfObject("Coil:Cooling:DX:VariableRefrigerantFlow", {
                "Name": f"CoolingCoil_for_{self.idf_get_objname(zone)}",
                "Availability Schedule Name": availability.name if for_cooling else "ALLOFF",
                "Gross Rated Total Cooling Capacity": "autosize" if for_cooling else 0.1,
                "Gross Rated Sensible Heat Ratio": 0.7,
                "Rated Air Flow Rate": supply_flow,
                "Coil Air Inlet Node": self.idf_get_airinletnodename(zone),
                "Coil Air Outlet Node": f"{self.idf_get_objname(zone)} CoolingCoil2HeatingCoil Air MiddleNode",
                "Cooling Capacity Ratio Modifier Function of Temperature Curve Name": f"Curve_for_{self.idf_get_objname(zone)}:CoolingCapaTemp",
                "Cooling Capacity Modifier Curve Function of Flow Fraction Name": f"Curve_for_{self.idf_get_objname(zone)}:CoolingCapaFlow",            
            }),
            IdfObject("Coil:Heating:DX:VariableRefrigerantFlow", {
                "Name": f"HeatingCoil_for_{self.idf_get_objname(zone)}",
                "Availability Schedule": availability.name if for_heating else "ALLOFF",
                "Gross Rated Heating Capacity": "autosize" if for_heating else 0.1,
                "Rated Air Flow Rate": supply_flow,
                "Coil Air Inlet Node": f"{self.idf_get_objname(zone)} CoolingCoil2HeatingCoil Air MiddleNode",
                "Coil Air Outlet Node": f"{self.idf_get_objname(zone)} HeatingCoil2Fan Air MiddleNode",
                "Heating Capacity Ratio Modifier Function of Temperature Curve Name": f"Curve_for_{self.idf_get_objname(zone)}:HeatingCapaTemp",
                "Heating Capacity Modifier Function of Flow Fraction Curve Name": f"Curve_for_{self.idf_get_objname(zone)}:HeatingCapaFlow",
            }),
            IdfObject("Fan:OnOff", {
                "Name": f"Fan_for_{self.idf_get_objname(zone)}",
                # KICT/MOLIT (2014), Evaluation Method Standardization, pp.156–158, 193–194.
                "End-Use Subcategory": (
                    "EPS_DX_INDOOR" if for_heating and for_cooling
                    else "EPS_HEATING" if for_heating else "EPS_COOLING"
                ),
                "Availability Schedule Name": availability.name,
                "Fan Total Efficiency": self.fan_efficiency,
                "Pressure Rise": self.fan_pressure,
                "Maximum Flow Rate": supply_flow,
                "Motor Efficiency": self.motor_efficiency,
                "Air Inlet Node Name" : f"{self.idf_get_objname(zone)} HeatingCoil2Fan Air MiddleNode",
                "Air Outlet Node Name": self.idf_get_airoutletnodename(zone)
            })
        ]
        
        indoor_obj = [
            IdfObject(self.idf_objtypename,{
                "Zone Terminal Unit Name": self.idf_get_objname(zone),
                "Terminal Unit Availability Schedule": availability.name,
                "Terminal Unit Air Inlet Node Name": self.idf_get_airinletnodename(zone),
                "Terminal Unit Air Outlet Node Name": self.idf_get_airoutletnodename(zone),
                "Cooling Supply Air Flow Rate"   : supply_flow,
                "No Cooling Supply Air Flow Rate": 0,
                "Heating Supply Air Flow Rate"   : supply_flow,
                "No Heating Supply Air Flow Rate": 0,
                "Cooling Outdoor Air Flow Rate": 0,
                "Heating Outdoor Air Flow Rate": 0,
                "No Load Outdoor Air Flow Rate": 0,
                # E+ 26.2 I/O Reference, ZoneHVAC:TerminalUnit:VariableRefrigerantFlow.
                # Schedule value 0 selects cycling fan operation (not fan lockout).
                "Supply Air Fan Operating Mode Schedule Name": "ALLOFF",
                "Supply Air Fan Object Type": "Fan:OnOff",
                "Supply Air Fan Placement": "DrawThrough",
                "Supply Air Fan Object Name": f"Fan_for_{self.idf_get_objname(zone)}",
                **({
                    "Cooling Coil Object Type": "Coil:Cooling:DX:VariableRefrigerantFlow",
                    "Cooling Coil Object Name": f"CoolingCoil_for_{self.idf_get_objname(zone)}",
                } if for_cooling else {}),
                **({
                    "Heating Coil Object Type": "Coil:Heating:DX:VariableRefrigerantFlow",
                    "Heating Coil Object Name": f"HeatingCoil_for_{self.idf_get_objname(zone)}",
                } if for_heating else {}),
            })
        ]

        component_obj = _configure_vrf_coils(
            component_obj,
            for_heating=for_heating, for_cooling=for_cooling,
        )

        postprocessors = [
            ZoneAirNodeAppender(self, zone),
            ZoneTerminalUnitAppender(self, zone),
            EquipmentListAppender(self, zone),
        ]
        
        return curve_obj + component_obj + indoor_obj, postprocessors
    
    """ representation
    """
    
    def __deepcopy__(self, memo):
        
        if id(self) in memo:
            return memo[id(self)]
        
        clone =  type(self)(
            name             = f"{self.name}:COPY",
            source           = self.source,
            fan_efficiency   = self.fan_efficiency,
            fan_pressure     = self.fan_pressure,
            motor_efficiency = self.motor_efficiency,
        )
        memo[id(self)] = clone
        return clone

    
class FanCoilUnit(SupplySystem):
    
    def __init__(self,
        name,
        source:SourceSystem|SourceGroup,
        *,
        fan_efficiency   = 0.7, # - 
        fan_pressure     = 75,  # Pa, EP 26.2 HVACTemplate:Zone:FanCoil example
        motor_efficiency = 0.9, # - 
        ) -> None:

        # https://bigladdersoftware.com/epx/docs/26-2/input-output-reference/group-hvac-templates.html#hvactemplatezonefancoil
        # user properties
        self.name = name
        
        # fundamental properties
        self.source = source
        
        # additional properties
        self.fan_efficiency   = fan_efficiency
        self.fan_pressure     = fan_pressure
        self.motor_efficiency = motor_efficiency
    
    @property
    def heatable(self) -> bool:
        return isinstance(self.source, Boiler|DistrictHeating|HotWaterSourceGroup)
        
    @property
    def coolable(self) -> bool:
        return isinstance(self.source, Chiller|DirectFiredAbsorptionChiller|DistrictCooling|ChilledWaterSourceGroup)
    
    """ idf-related
    """
    
    @property
    def idf_objtypename(self) -> str:
        return "ZoneHVAC:FourPipeFanCoil"
    
    def to_idf_object(self,
        zone       :Zone,
        for_heating:bool,
        for_cooling:bool,
        availability:None|Schedule=None,
        ) -> tuple[list[IdfObject], list[SupplySystemToIdfPostProcessor]]:
        
        if availability is None:
            availability = zone.profile.hvac_availability
        
        curve_obj = [
            IdfObject("Curve:Exponent",[
                f"Curve_for_{self.idf_get_objname(zone)}:PowerSpeedRatio",
                0,1,3,
                0,1.5,0.01,1.5,
            ]),
            IdfObject("Curve:Cubic",[
                f"Curve_for_{self.idf_get_objname(zone)}:EffSpeedRatio",
                0.33856828, 1.72644131, -1.49280132, 0.42776208,
                0,1.5,0.3,1
            ]),
        ]
        
        component_obj = [
            IdfObject("OutdoorAir:Mixer",{
                "Name": f"OAmixer_for_{self.idf_get_objname(zone)}",
                "Mixed Air Node Name"         : f"{self.idf_get_objname(zone)} OAmixer2Fan Air MiddleNode",
                "Outdoor Air Stream Node Name": f"OAmixer_for_{self.idf_get_objname(zone)} Air OutdoorNode",
                "Relief Air Stream Node Name" : f"OAmixer_for_{self.idf_get_objname(zone)} Air ReliefNode",
                "Return Air Stream Node Name" : self.idf_get_airinletnodename(zone),
            }),
            IdfObject("OutdoorAir:NodeList", [
                f"OAmixer_for_{self.idf_get_objname(zone)} Air OutdoorNode",
            ]),
            IdfObject("Fan:OnOff", {
                "Name": f"Fan_for_{self.idf_get_objname(zone)}",
                # KICT/MOLIT (2014), Evaluation Method Standardization, pp.156–158, 193–194.
                "End-Use Subcategory": "EPS_HEATING" if for_heating else "EPS_COOLING",
                "Availability Schedule Name": availability.name,
                "Fan Total Efficiency": self.fan_efficiency,
                "Pressure Rise": self.fan_pressure,
                "Maximum Flow Rate": "autosize",
                "Motor Efficiency": self.motor_efficiency,
                "Air Inlet Node Name": f"{self.idf_get_objname(zone)} OAmixer2Fan Air MiddleNode",
                "Air Outlet Node Name": f"{self.idf_get_objname(zone)} Fan2CoolingCoil Air MiddleNode",
                "Fan Power Ratio Function of Speed Ratio Curve Name": f"Curve_for_{self.idf_get_objname(zone)}:PowerSpeedRatio",
                "Fan Efficiency Ratio Function of Speed Ratio Curve Name": f"Curve_for_{self.idf_get_objname(zone)}:EffSpeedRatio"
            }),
            IdfObject("Coil:Cooling:Water", {
                "Name": f"CoolingCoil_for_{self.idf_get_objname(zone)}",
                "Availability Schedule Name": availability.name if for_cooling else "ALLOFF",
                "Water Inlet Node Name": f"CoolingCoil_for_{self.idf_get_objname(zone)} Water InletNode",
                "Water Outlet Node Name": f"CoolingCoil_for_{self.idf_get_objname(zone)} Water OutletNode",
                "Air Inlet Node Name": f"{self.idf_get_objname(zone)} Fan2CoolingCoil Air MiddleNode",
                "Air Outlet Node Name": f"{self.idf_get_objname(zone)} CoolingCoil2HeatingCoil Air MiddleNode",
            }),
            IdfObject("Coil:Heating:Water", {
                "Name": f"HeatingCoil_for_{self.idf_get_objname(zone)}",
                "Availability Schedule Name": availability.name if for_heating else "ALLOFF",
                "Water Inlet Node Name": f"HeatingCoil_for_{self.idf_get_objname(zone)} Water InletNode",
                "Water Outlet Node Name": f"HeatingCoil_for_{self.idf_get_objname(zone)} Water OutletNode",
                "Air Inlet Node Name": f"{self.idf_get_objname(zone)} CoolingCoil2HeatingCoil Air MiddleNode",
                "Air Outlet Node Name": self.idf_get_airoutletnodename(zone),
            }),
        ]
        
        fcu_obj = [
            IdfObject("ZoneHVAC:FourPipeFanCoil", {
                "Name": self.idf_get_objname(zone),
                "Availability Schedule Name": availability.name,
                # FCU has no outdoor-air supply; cycle the native OnOff fan with coil load.
                "Capacity Control Method": "CyclingFan",
                "Maximum Supply Air Flow Rate": "autosize",
                "Maximum Outdoor Air Flow Rate": 0,
                "Air Inlet Node Name": self.idf_get_airinletnodename(zone),
                "Air Outlet Node Name": self.idf_get_airoutletnodename(zone),
                "Outdoor Air Mixer Object Type": "OutdoorAir:Mixer",
                "Outdoor Air Mixer Name": f"OAmixer_for_{self.idf_get_objname(zone)}",
                "Supply Air Fan Object Type": "Fan:OnOff",
                "Supply Air Fan Name": f"Fan_for_{self.idf_get_objname(zone)}",
                "Cooling Coil Object Type": "Coil:Cooling:Water",
                "Cooling Coil Name": f"CoolingCoil_for_{self.idf_get_objname(zone)}",
                "Maximum Cold Water Flow Rate": "autosize" if for_cooling else 0,
                "Minimum Cold Water Flow Rate": 0,
                "Heating Coil Object Type": "Coil:Heating:Water",
                "Heating Coil Name": f"HeatingCoil_for_{self.idf_get_objname(zone)}",
                "Maximum Hot Water Flow Rate": "autosize" if for_heating else 0,
                "Minimum Hot Water Flow Rate": 0,
            })
        ]
        
        if for_heating:
            branch_obj = [
                IdfObject("Branch", {
                    "Name": self.idf_get_demandbranchname(zone),
                    "Component 1 Object Type": "Coil:Heating:Water",
                    "Component 1 Name": f"HeatingCoil_for_{self.idf_get_objname(zone)}",
                    "Component 1 Inlet Node Name" : f"HeatingCoil_for_{self.idf_get_objname(zone)} Water InletNode" ,
                    "Component 1 Outlet Node Name": f"HeatingCoil_for_{self.idf_get_objname(zone)} Water OutletNode",
                }),
                IdfObject("Branch", {
                    "Name": f"NonUsed_{self.idf_get_demandbranchname(zone)}",
                    "Component 1 Object Type": "Coil:Cooling:Water",
                    "Component 1 Name": f"CoolingCoil_for_{self.idf_get_objname(zone)}",
                    "Component 1 Inlet Node Name" : f"CoolingCoil_for_{self.idf_get_objname(zone)} Water InletNode" ,
                    "Component 1 Outlet Node Name": f"CoolingCoil_for_{self.idf_get_objname(zone)} Water OutletNode",
                }),
            ]
            
            nonusedsource = DistrictCooling(
                f"NonUsedChiller_for_{self.idf_get_objname(zone)}",
                1E-10,
            )
            nonusedloop_obj = nonusedsource.to_idf_object()
            
        if for_cooling:
            branch_obj = [
                IdfObject("Branch", {
                    "Name": f"NonUsed_{self.idf_get_demandbranchname(zone)}",
                    "Component 1 Object Type": "Coil:Heating:Water",
                    "Component 1 Name": f"HeatingCoil_for_{self.idf_get_objname(zone)}",
                    "Component 1 Inlet Node Name" : f"HeatingCoil_for_{self.idf_get_objname(zone)} Water InletNode" ,
                    "Component 1 Outlet Node Name": f"HeatingCoil_for_{self.idf_get_objname(zone)} Water OutletNode",
                }),
                IdfObject("Branch", {
                    "Name": self.idf_get_demandbranchname(zone),
                    "Component 1 Object Type": "Coil:Cooling:Water",
                    "Component 1 Name": f"CoolingCoil_for_{self.idf_get_objname(zone)}",
                    "Component 1 Inlet Node Name" : f"CoolingCoil_for_{self.idf_get_objname(zone)} Water InletNode" ,
                    "Component 1 Outlet Node Name": f"CoolingCoil_for_{self.idf_get_objname(zone)} Water OutletNode",
                }),
            ]
            
            nonusedsource = Boiler(
                f"NonUsedBoiler_for_{self.idf_get_objname(zone)}",
                Fuel.COAL,
                1E-10,
                1E-10,
            )
            nonusedloop_obj = nonusedsource.to_idf_object()
        
        # off     
        nonusedloop_availability_obj = [obj for obj in nonusedloop_obj if obj.idd.name == "AvailabilityManager:Scheduled"][0]
        nonusedloop_availability_obj["Schedule Name"] = "ALLOFF"
        
        # splitter
        nonusedloop_demandsplitter_obj = [obj for obj in nonusedloop_obj if (obj.idd.name == "Connector:Splitter") and obj["Name"] == nonusedsource.idf_demandsplittername][0]
        num_current_branches = DemandBranchAppender.count_current_branches_connector(nonusedloop_demandsplitter_obj)
        nonusedloop_demandsplitter_obj[f"Outlet Branch {num_current_branches+1} Name"] = f"NonUsed_{self.idf_get_demandbranchname(zone)}"
        
        # mixer
        nonusedloop_demandmixer_obj = [obj for obj in nonusedloop_obj if (obj.idd.name == "Connector:Mixer") and obj["Name"] == nonusedsource.idf_demandmixername][0]
        num_current_branches = DemandBranchAppender.count_current_branches_connector(nonusedloop_demandmixer_obj)
        nonusedloop_demandmixer_obj[f"Inlet Branch {num_current_branches+1} Name"] = f"NonUsed_{self.idf_get_demandbranchname(zone)}"
        
        # branchlist
        nonusedloop_demandbranchlist_obj = [obj for obj in nonusedloop_obj if (obj.idd.name == "BranchList") and obj["Name"] == nonusedsource.idf_demandbranchlistname][0]
        num_current_branches = DemandBranchAppender.count_current_branches_branchlist(nonusedloop_demandbranchlist_obj)
        lastbranch = nonusedloop_demandbranchlist_obj[f"Branch {num_current_branches} Name"]
        nonusedloop_demandbranchlist_obj[f"Branch {num_current_branches} Name"] = f"NonUsed_{self.idf_get_demandbranchname(zone)}"
        nonusedloop_demandbranchlist_obj[f"Branch {num_current_branches+1} Name"] = lastbranch
        
        postprocessors = [
            DemandBranchAppender(self, zone),
            ZoneAirNodeAppender(self, zone),
            EquipmentListAppender(self, zone),
        ]
        
        return curve_obj + component_obj + fcu_obj + branch_obj + nonusedloop_obj, postprocessors
    
    
class AirHandlingUnit(SupplySystem):

    def __init__(self,
        name:str,
        source:SourceSystem|SourceGroup,
        airflow_type:str,
        airflow_rate:int|float|None=None,
        heating_efficiency:int|float=0,
        cooling_efficiency:int|float=0,
        *,
        fan_efficiency:int|float=0.7,
        fan_pressure:int|float|None=None,
        motor_efficiency:int|float=0.9,
        ) -> None:

        # user properties
        self.name = name

        # fundamental properties
        self.source             = source
        self.airflow_type       = airflow_type
        self.airflow_rate       = airflow_rate
        self.heating_efficiency = heating_efficiency
        self.cooling_efficiency = cooling_efficiency

        # additional properties
        self.fan_efficiency   = fan_efficiency
        # EP 26.2 HVAC Templates: constant volume 600 Pa; VAV 1000 Pa.
        # https://bigladdersoftware.com/epx/docs/26-2/input-output-reference/group-hvac-templates.html
        self.fan_pressure     = (600 if airflow_type == "constant" else 1000) if fan_pressure is None else fan_pressure
        self.motor_efficiency = motor_efficiency

        self.validate_properties()

    @property
    def provides_outdoor_air(self) -> bool:
        return True

    def validate_properties(self) -> None:

        if self.airflow_type not in ("constant", "variable"):
            raise ValueError("airflow_type must be 'constant' or 'variable'.")

        for name, minimum, maximum, allow_none in (
            ("airflow_rate", math.nextafter(0, math.inf), math.inf, True),
            ("heating_efficiency", 0, 1, False),
            ("cooling_efficiency", 0, 1, False),
            ("fan_pressure", 0, math.inf, False),
            ("fan_efficiency", math.nextafter(0, math.inf), 1, False),
            ("motor_efficiency", math.nextafter(0, math.inf), 1, False),
        ):
            value = getattr(self, name)
            if value is None and allow_none:
                continue
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise TypeError(f"{name} must be numeric.")
            if not math.isfinite(value) or not minimum <= value <= maximum:
                raise ValueError(f"Invalid {name}: {value!r}.")

    """ idf-related
    """

    @staticmethod
    def idf_get_emsname(name:str) -> str:

        name = name.replace("_", "__")
        return "".join(
            character
            if character.isascii() and (character.isalnum() or character == "_")
            else f"_{ord(character):x}_"
            for character in name
        )

    def idf_get_airflow_rate(self,
        zone:Zone,
        outdoor_airflow_rate:int|float,
        airflow_fraction:float=1.0,
        ) -> float|str:

        self.validate_properties()
        return super().idf_get_airflow_rate(
            zone,
            outdoor_airflow_rate,
            airflow_fraction,
            airflow_rate=self.airflow_rate,
        )
    
    def to_idf_heatrecovery_object(self,
        zone:Zone,
        outdoor_airflow_rate:int|float,
        availability:Schedule,
        ) -> list[IdfObject]:

        name = self.idf_get_objname(zone)
        zone_name = zone.name
        outdoor_air_node_name = self.idf_get_outdoorairnodename(zone)
        availability_schedule_name = availability.name
        heating_efficiency = self.heating_efficiency
        cooling_efficiency = self.cooling_efficiency

        if outdoor_airflow_rate == 0 or (heating_efficiency == 0 and cooling_efficiency == 0):
            return []

        prefix = f"AHUHX_{self.idf_get_emsname(name)}"
        sensor_specs = (
            ("To", "Environment", "Site Outdoor Air Drybulb Temperature"),
            ("Wo", "Environment", "Site Outdoor Air Humidity Ratio"),
            ("Pb", "Environment", "Site Outdoor Air Barometric Pressure"),
            ("Tr", zone_name, "Zone Mean Air Temperature"),
            ("Wr", zone_name, "Zone Air Humidity Ratio"),
            ("Avail", availability_schedule_name, "Schedule Value"),
        )
        objects = [
            IdfObject("EnergyManagementSystem:Sensor", [
                f"{prefix}_{suffix}", key, output_variable,
            ])
            for suffix, key, output_variable in sensor_specs
        ]
        objects += [
            IdfObject("EnergyManagementSystem:Actuator", [
                f"{prefix}_Tdb", outdoor_air_node_name,
                "Outdoor Air System Node", "Drybulb Temperature",
            ]),
            IdfObject("EnergyManagementSystem:Actuator", [
                f"{prefix}_Twb", outdoor_air_node_name,
                "Outdoor Air System Node", "Wetbulb Temperature",
            ]),
        ]
        lines = [
            f"SET {prefix}_Tdb = Null",
            f"SET {prefix}_Twb = Null",
            f"IF {prefix}_Avail > 0",
            f"  IF {prefix}_To < {prefix}_Tr",
            f"    SET eta = {heating_efficiency:.12g}",
            "  ELSE",
            f"    SET eta = {cooling_efficiency:.12g}",
            "  ENDIF",
            "  IF eta > 0",
            f"    SET ho = @HFnTdbW {prefix}_To {prefix}_Wo",
            f"    SET hr = @HFnTdbW {prefix}_Tr {prefix}_Wr",
            "    SET hx = ho + eta * (hr - ho)",
            f"    SET wx = {prefix}_Wo + eta * ({prefix}_Wr - {prefix}_Wo)",
            "    SET wx = @Max 0.00001 wx",
            "    SET tx = @TdbFnHW hx wx",
            f"    SET tsat = @TsatFnHPb hx {prefix}_Pb",
            "    IF tx < tsat",
            "      SET tx = tsat",
            "      SET wx = @WFnTdbH tx hx",
            "    ENDIF",
            f"    SET twb = @TwbFnTdbWPb tx wx {prefix}_Pb",
            "    SET twb = @Min tx twb",
            f"    SET {prefix}_Tdb = tx",
            f"    SET {prefix}_Twb = twb",
            "  ENDIF",
            "ENDIF",
        ]
        objects += [
            IdfObject("EnergyManagementSystem:Program", [
                f"{prefix}_Program", *lines,
            ]),
            IdfObject("EnergyManagementSystem:ProgramCallingManager", [
                f"{prefix}_Manager", "BeginTimestepBeforePredictor",
                f"{prefix}_Program",
            ]),
        ]
        return objects

    """ representation
    """

    def __deepcopy__(self, memo):

        if id(self) in memo:
            return memo[id(self)]
        clone = type(self)(
            name=f"{self.name}:COPY",
            source=self.source,
            airflow_type=self.airflow_type,
            airflow_rate=self.airflow_rate,
            heating_efficiency=self.heating_efficiency,
            cooling_efficiency=self.cooling_efficiency,
            fan_efficiency=self.fan_efficiency,
            fan_pressure=self.fan_pressure,
            motor_efficiency=self.motor_efficiency,
        )
        memo[id(self)] = clone
        
        return clone

class HydronicAirHandlingUnit(AirHandlingUnit):

    @property
    def heatable(self) -> bool:
        return isinstance(self.source, Boiler|DistrictHeating|HotWaterSourceGroup)

    @property
    def coolable(self) -> bool:
        return isinstance(self.source, Chiller|DirectFiredAbsorptionChiller|DistrictCooling|ChilledWaterSourceGroup)

    """ idf-related
    """

    @property
    def idf_objtypename(self) -> str:
        return "ZoneHVAC:FourPipeFanCoil"

    def idf_get_outdoorairnodename(self, zone:Zone) -> str:
        return f"OAmixer_for_{self.idf_get_objname(zone)} Air OutdoorNode"

    def to_idf_coilcontrol_object(self,
        zone:Zone,
        for_heating:bool,
        for_cooling:bool,
        availability:Schedule,
        fan_availability:Schedule,
        ) -> list[IdfObject]:

        # Control only this AHU's active water-coil inlet nodes.
        coil_nodes = []
        if for_cooling:
            coil_nodes.append((
                f"CoolingCoil_for_{self.idf_get_objname(zone)}",
                f"CoolingCoil_for_{self.idf_get_objname(zone)} Water InletNode",
            ))
        if for_heating:
            coil_nodes.append((
                f"HeatingCoil_for_{self.idf_get_objname(zone)}",
                f"HeatingCoil_for_{self.idf_get_objname(zone)} Water InletNode",
            ))

        availability_schedule_name = availability.name
        fan_availability_schedule_name = fan_availability.name
        coil_obj = []
        for coil_name, water_inlet_node_name in coil_nodes:
            prefix = f"AHUValve_{self.idf_get_emsname(coil_name)}"
            sensor = f"{prefix}_Availability"
            fan_sensor = f"{prefix}_FanAvailability"
            actuator = f"{prefix}_MaximumFlow"
            program = f"{prefix}_Program"
            coil_obj.extend([
                IdfObject("EnergyManagementSystem:Sensor", [
                    sensor, availability_schedule_name, "Schedule Value",
                ]),
                IdfObject("EnergyManagementSystem:Sensor", [
                    fan_sensor, fan_availability_schedule_name, "Schedule Value",
                ]),
                IdfObject("EnergyManagementSystem:Actuator", [
                    actuator, water_inlet_node_name,
                    "System Node Setpoint", "Mass Flow Rate Maximum Available Setpoint",
                ]),
                IdfObject("EnergyManagementSystem:Program", [
                    program,
                    f"IF ({sensor} > 0) && ({fan_sensor} > 0)",
                    f"  SET {actuator} = Null",
                    "ELSE",
                    f"  SET {actuator} = 0",
                    "ENDIF",
                ]),
                IdfObject("EnergyManagementSystem:ProgramCallingManager", [
                    f"{prefix}_Manager", "InsideHVACSystemIterationLoop", program,
                ]),
            ])

        return coil_obj

    def to_idf_object(self,
        zone       :Zone,
        for_heating:bool,
        for_cooling:bool,
        availability:None|Schedule=None,
        *,
        outdoor_airflow_rate:int|float,
        fan_availability:Schedule,
        outdoor_air_fraction:Schedule,
        airflow_fraction:float=1.0,
        ) -> tuple[list[IdfObject], list[SupplySystemToIdfPostProcessor]]:

        if availability is None:
            availability = zone.profile.hvac_availability
        if availability is None:
            availability = Schedule.from_constant("ALLON", 1, type=ScheduleType.ONOFF)

        supply_flow = self.idf_get_airflow_rate(zone, outdoor_airflow_rate, airflow_fraction)
        outdoor_flow = float(outdoor_airflow_rate)
        outdoor_ratio = outdoor_flow / supply_flow if isinstance(supply_flow, (int, float)) else 0
        control_method = (
            "ConstantFanVariableFlow"
            if self.airflow_type == "constant"
            else "ASHRAE90VariableFan"
        )

        curve_obj = [
            IdfObject("Curve:Exponent",[
                f"Curve_for_{self.idf_get_objname(zone)}:PowerSpeedRatio",
                0,1,3,
                0,1.5,0.01,1.5,
            ]),
            IdfObject("Curve:Cubic",[
                f"Curve_for_{self.idf_get_objname(zone)}:EffSpeedRatio",
                0.33856828, 1.72644131, -1.49280132, 0.42776208,
                0,1.5,0.3,1
            ]),
        ]

        component_obj = [
            IdfObject("OutdoorAir:Mixer",{
                "Name": f"OAmixer_for_{self.idf_get_objname(zone)}",
                "Mixed Air Node Name"         : f"{self.idf_get_objname(zone)} OAmixer2Fan Air MiddleNode",
                "Outdoor Air Stream Node Name": f"OAmixer_for_{self.idf_get_objname(zone)} Air OutdoorNode",
                "Relief Air Stream Node Name" : f"OAmixer_for_{self.idf_get_objname(zone)} Air ReliefNode",
                "Return Air Stream Node Name" : self.idf_get_airinletnodename(zone),
            }),
            IdfObject("OutdoorAir:NodeList", [
                f"OAmixer_for_{self.idf_get_objname(zone)} Air OutdoorNode",
            ]),
            IdfObject("Fan:OnOff", {
                "Name": f"Fan_for_{self.idf_get_objname(zone)}",
                # KICT/MOLIT (2014), Evaluation Method Standardization, pp.114–119.
                "End-Use Subcategory": "EPS_CIRCULATION",
                "Availability Schedule Name": fan_availability.name,
                "Fan Total Efficiency": self.fan_efficiency,
                "Pressure Rise": self.fan_pressure,
                "Maximum Flow Rate": supply_flow,
                "Motor Efficiency": self.motor_efficiency,
                "Air Inlet Node Name": f"{self.idf_get_objname(zone)} OAmixer2Fan Air MiddleNode",
                "Air Outlet Node Name": f"{self.idf_get_objname(zone)} Fan2CoolingCoil Air MiddleNode",
                "Fan Power Ratio Function of Speed Ratio Curve Name": f"Curve_for_{self.idf_get_objname(zone)}:PowerSpeedRatio",
                "Fan Efficiency Ratio Function of Speed Ratio Curve Name": f"Curve_for_{self.idf_get_objname(zone)}:EffSpeedRatio"
            }),
            IdfObject("Coil:Cooling:Water", {
                "Name": f"CoolingCoil_for_{self.idf_get_objname(zone)}",
                "Availability Schedule Name": availability.name if for_cooling else "ALLOFF",
                "Water Inlet Node Name": f"CoolingCoil_for_{self.idf_get_objname(zone)} Water InletNode",
                "Water Outlet Node Name": f"CoolingCoil_for_{self.idf_get_objname(zone)} Water OutletNode",
                "Air Inlet Node Name": f"{self.idf_get_objname(zone)} Fan2CoolingCoil Air MiddleNode",
                "Air Outlet Node Name": f"{self.idf_get_objname(zone)} CoolingCoil2HeatingCoil Air MiddleNode",
            }),
            IdfObject("Coil:Heating:Water", {
                "Name": f"HeatingCoil_for_{self.idf_get_objname(zone)}",
                "Availability Schedule Name": availability.name if for_heating else "ALLOFF",
                "Water Inlet Node Name": f"HeatingCoil_for_{self.idf_get_objname(zone)} Water InletNode",
                "Water Outlet Node Name": f"HeatingCoil_for_{self.idf_get_objname(zone)} Water OutletNode",
                "Air Inlet Node Name": f"{self.idf_get_objname(zone)} CoolingCoil2HeatingCoil Air MiddleNode",
                "Air Outlet Node Name": self.idf_get_airoutletnodename(zone),
            }),
        ]

        ahu_obj = [
            IdfObject("ZoneHVAC:FourPipeFanCoil", {
                "Name": self.idf_get_objname(zone),
                "Availability Schedule Name": fan_availability.name,
                "Capacity Control Method": control_method,
                "Maximum Supply Air Flow Rate": supply_flow,
                "Low Speed Supply Air Flow Ratio": max(0.5, outdoor_ratio),
                "Medium Speed Supply Air Flow Ratio": max(0.66, outdoor_ratio),
                "Maximum Outdoor Air Flow Rate": outdoor_flow,
                "Outdoor Air Schedule Name": outdoor_air_fraction.name,
                "Supply Air Fan Operating Mode Schedule Name": "ALLON",
                "Minimum Supply Air Temperature in Cooling Mode": 14,
                "Maximum Supply Air Temperature in Heating Mode": 50,
                "Air Inlet Node Name": self.idf_get_airinletnodename(zone),
                "Air Outlet Node Name": self.idf_get_airoutletnodename(zone),
                "Outdoor Air Mixer Object Type": "OutdoorAir:Mixer",
                "Outdoor Air Mixer Name": f"OAmixer_for_{self.idf_get_objname(zone)}",
                "Supply Air Fan Object Type": "Fan:OnOff",
                "Supply Air Fan Name": f"Fan_for_{self.idf_get_objname(zone)}",
                "Cooling Coil Object Type": "Coil:Cooling:Water",
                "Cooling Coil Name": f"CoolingCoil_for_{self.idf_get_objname(zone)}",
                "Maximum Cold Water Flow Rate": "autosize" if for_cooling else 0,
                "Minimum Cold Water Flow Rate": 0,
                "Heating Coil Object Type": "Coil:Heating:Water",
                "Heating Coil Name": f"HeatingCoil_for_{self.idf_get_objname(zone)}",
                "Maximum Hot Water Flow Rate": "autosize" if for_heating else 0,
                "Minimum Hot Water Flow Rate": 0,
            })
        ]

        if for_heating:
            branch_obj = [
                IdfObject("Branch", {
                    "Name": self.idf_get_demandbranchname(zone),
                    "Component 1 Object Type": "Coil:Heating:Water",
                    "Component 1 Name": f"HeatingCoil_for_{self.idf_get_objname(zone)}",
                    "Component 1 Inlet Node Name" : f"HeatingCoil_for_{self.idf_get_objname(zone)} Water InletNode" ,
                    "Component 1 Outlet Node Name": f"HeatingCoil_for_{self.idf_get_objname(zone)} Water OutletNode",
                }),
                IdfObject("Branch", {
                    "Name": f"NonUsed_{self.idf_get_demandbranchname(zone)}",
                    "Component 1 Object Type": "Coil:Cooling:Water",
                    "Component 1 Name": f"CoolingCoil_for_{self.idf_get_objname(zone)}",
                    "Component 1 Inlet Node Name" : f"CoolingCoil_for_{self.idf_get_objname(zone)} Water InletNode" ,
                    "Component 1 Outlet Node Name": f"CoolingCoil_for_{self.idf_get_objname(zone)} Water OutletNode",
                }),
            ]

            nonusedsource = DistrictCooling(
                f"NonUsedChiller_for_{self.idf_get_objname(zone)}",
                1E-10,
            )
            nonusedloop_obj = nonusedsource.to_idf_object()

        if for_cooling:
            branch_obj = [
                IdfObject("Branch", {
                    "Name": f"NonUsed_{self.idf_get_demandbranchname(zone)}",
                    "Component 1 Object Type": "Coil:Heating:Water",
                    "Component 1 Name": f"HeatingCoil_for_{self.idf_get_objname(zone)}",
                    "Component 1 Inlet Node Name" : f"HeatingCoil_for_{self.idf_get_objname(zone)} Water InletNode" ,
                    "Component 1 Outlet Node Name": f"HeatingCoil_for_{self.idf_get_objname(zone)} Water OutletNode",
                }),
                IdfObject("Branch", {
                    "Name": self.idf_get_demandbranchname(zone),
                    "Component 1 Object Type": "Coil:Cooling:Water",
                    "Component 1 Name": f"CoolingCoil_for_{self.idf_get_objname(zone)}",
                    "Component 1 Inlet Node Name" : f"CoolingCoil_for_{self.idf_get_objname(zone)} Water InletNode" ,
                    "Component 1 Outlet Node Name": f"CoolingCoil_for_{self.idf_get_objname(zone)} Water OutletNode",
                }),
            ]

            nonusedsource = Boiler(
                f"NonUsedBoiler_for_{self.idf_get_objname(zone)}",
                Fuel.COAL,
                1E-10,
                1E-10,
            )
            nonusedloop_obj = nonusedsource.to_idf_object()

        # off
        nonusedloop_availability_obj = [obj for obj in nonusedloop_obj if obj.idd.name == "AvailabilityManager:Scheduled"][0]
        nonusedloop_availability_obj["Schedule Name"] = "ALLOFF"

        # splitter
        nonusedloop_demandsplitter_obj = [obj for obj in nonusedloop_obj if (obj.idd.name == "Connector:Splitter") and obj["Name"] == nonusedsource.idf_demandsplittername][0]
        num_current_branches = DemandBranchAppender.count_current_branches_connector(nonusedloop_demandsplitter_obj)
        nonusedloop_demandsplitter_obj[f"Outlet Branch {num_current_branches+1} Name"] = f"NonUsed_{self.idf_get_demandbranchname(zone)}"

        # mixer
        nonusedloop_demandmixer_obj = [obj for obj in nonusedloop_obj if (obj.idd.name == "Connector:Mixer") and obj["Name"] == nonusedsource.idf_demandmixername][0]
        num_current_branches = DemandBranchAppender.count_current_branches_connector(nonusedloop_demandmixer_obj)
        nonusedloop_demandmixer_obj[f"Inlet Branch {num_current_branches+1} Name"] = f"NonUsed_{self.idf_get_demandbranchname(zone)}"

        # branchlist
        nonusedloop_demandbranchlist_obj = [obj for obj in nonusedloop_obj if (obj.idd.name == "BranchList") and obj["Name"] == nonusedsource.idf_demandbranchlistname][0]
        num_current_branches = DemandBranchAppender.count_current_branches_branchlist(nonusedloop_demandbranchlist_obj)
        lastbranch = nonusedloop_demandbranchlist_obj[f"Branch {num_current_branches} Name"]
        nonusedloop_demandbranchlist_obj[f"Branch {num_current_branches} Name"] = f"NonUsed_{self.idf_get_demandbranchname(zone)}"
        nonusedloop_demandbranchlist_obj[f"Branch {num_current_branches+1} Name"] = lastbranch

        control_obj = self.to_idf_coilcontrol_object(
            zone, for_heating, for_cooling, availability, fan_availability,
        )
        heatrecovery_obj = self.to_idf_heatrecovery_object(
            zone, outdoor_flow, fan_availability,
        )

        postprocessors = [
            DemandBranchAppender(self, zone),
            ZoneAirNodeAppender(self, zone),
            EquipmentListAppender(self, zone),
        ]

        return (
            curve_obj + component_obj + ahu_obj + branch_obj
            + nonusedloop_obj + control_obj + heatrecovery_obj,
            postprocessors,
        )
        

class RefrigerantAirHandlingUnit(AirHandlingUnit):

    @property
    def heatable(self) -> bool:
        return self.source.heatable

    @property
    def coolable(self) -> bool:
        return self.source.coolable

    """ idf-related
    """

    @property
    def idf_objtypename(self) -> str:
        return "ZoneHVAC:TerminalUnit:VariableRefrigerantFlow"

    def idf_get_units(self) -> list[RefrigerantAirHandlingUnit]:

        if not isinstance(self.source, RefrigerantSourceGroup):
            return [self]

        groups = self.source.idf_get_groups()
        if len(groups) == 1:
            return [self]

        units = []
        for group in groups:
            unit = copy(self)
            unit.name = f"{self.name}:{group.systems[0].fuel.value}"
            unit.source = group
            units.append(unit)

        return units

    def idf_get_primaryairobjname(self, zone:Zone) -> str:

        return f"PrimaryAir_for_{self.idf_get_objname(zone)}"

    def idf_get_outdoorairnodename(self, zone:Zone) -> str:

        return f"{self.idf_get_primaryairobjname(zone)} OutdoorAirNode"

    def to_idf_outdoorair_object(self,
        zone:Zone,
        outdoor_airflow_rate:int|float,
        fan_availability:Schedule,
        outdoor_air_fraction:Schedule,
        ) -> list[IdfObject]:
        """Generate the primary air system with occupancy-based outdoor air.

        FixedMinimum controls the outdoor airflow. The primary air loop can
        recirculate zone air when its total airflow exceeds the required OA.
        The transport fan has zero pressure rise.
        """

        qoa = outdoor_airflow_rate
        if isinstance(qoa, bool) or not isinstance(qoa, (int, float)):
            raise TypeError("outdoor_airflow_rate must be a real number.")
        if not math.isfinite(qoa) or qoa <= 0:
            raise ValueError("Primary outdoor airflow rate must be positive and finite.")
        objname = self.idf_get_primaryairobjname(zone)
        unit_name = self.idf_get_objname(zone)
        unit_inlet = self.idf_get_airinletnodename(zone)
        objects = [
            IdfObject("DesignSpecification:OutdoorAir", {
                "Name": f"{objname} DSOA",
                "Outdoor Air Method": "Flow/Zone",
                "Outdoor Air Flow per Person": 0,
                "Outdoor Air Flow per Zone Floor Area": 0,
                "Outdoor Air Flow per Zone": qoa,
                "Outdoor Air Flow Air Changes per Hour": 0,
                "Outdoor Air Schedule Name": outdoor_air_fraction.name,
            }),
            IdfObject("AirTerminal:SingleDuct:Mixer", {
                "Name": f"{objname} InletMixer",
                "ZoneHVAC Unit Object Type": self.idf_objtypename,
                "ZoneHVAC Unit Object Name": unit_name,
                "Mixer Outlet Node Name": unit_inlet,
                "Mixer Primary Air Inlet Node Name": f"{objname} PrimaryInlet",
                "Mixer Secondary Air Inlet Node Name": f"{objname} SecondaryInlet",
                "Mixer Connection Type": "InletSide",
                "Design Specification Outdoor Air Object Name": f"{objname} DSOA",
                "Per Person Ventilation Rate Mode": "DesignOccupancy",
            }),
            IdfObject("ZoneHVAC:AirDistributionUnit", {
                "Name": f"{objname} ADU",
                "Air Distribution Unit Outlet Node Name": unit_inlet,
                "Air Terminal Object Type": "AirTerminal:SingleDuct:Mixer",
                "Air Terminal Name": f"{objname} InletMixer",
            }),
            IdfObject("OutdoorAir:Node", {
                "Name": f"{objname} OutdoorAirNode",
            }),
            IdfObject("OutdoorAir:Mixer", {
                "Name": f"{objname} OAMixer",
                "Mixed Air Node Name": f"{objname} MixedNode",
                "Outdoor Air Stream Node Name": f"{objname} OutdoorAirNode",
                "Relief Air Stream Node Name": f"{objname} ReliefNode",
                "Return Air Stream Node Name": f"{objname} SupplyInlet",
            }),
            IdfObject("Controller:OutdoorAir", {
                "Name": f"{objname} OAController",
                "Relief Air Outlet Node Name": f"{objname} ReliefNode",
                "Return Air Node Name": f"{objname} SupplyInlet",
                "Mixed Air Node Name": f"{objname} MixedNode",
                "Actuator Node Name": f"{objname} OutdoorAirNode",
                "Minimum Outdoor Air Flow Rate": qoa,
                "Maximum Outdoor Air Flow Rate": qoa,
                "Economizer Control Type": "NoEconomizer",
                "Economizer Control Action Type": "ModulateFlow",
                "Lockout Type": "NoLockout",
                "Minimum Limit Type": "FixedMinimum",
                "Minimum Outdoor Air Schedule Name": outdoor_air_fraction.name,
                "Minimum Fraction of Outdoor Air Schedule Name": "ALLOFF",
                "Maximum Fraction of Outdoor Air Schedule Name": "ALLON",
            }),
            IdfObject("AirLoopHVAC:ControllerList", [
                f"{objname} OAControllers", "Controller:OutdoorAir", f"{objname} OAController",
            ]),
            IdfObject("AirLoopHVAC:OutdoorAirSystem:EquipmentList", [
                f"{objname} OAEquipment", "OutdoorAir:Mixer", f"{objname} OAMixer",
            ]),
            IdfObject("AirLoopHVAC:OutdoorAirSystem", [
                f"{objname} OASystem", f"{objname} OAControllers", f"{objname} OAEquipment",
            ]),
            IdfObject("Fan:ConstantVolume", {
                "Name": f"{objname} TransportFan",
                "Availability Schedule Name": fan_availability.name,
                "Fan Total Efficiency": 1,
                "Pressure Rise": 0,
                "Maximum Flow Rate": qoa,
                "Motor Efficiency": 1,
                "Motor In Airstream Fraction": 0,
                "Air Inlet Node Name": f"{objname} MixedNode",
                "Air Outlet Node Name": f"{objname} SupplyOutlet",
                # KICT/MOLIT (2014), Evaluation Method Standardization, pp.114–119.
                "End-Use Subcategory": "EPS_CIRCULATION",
            }),
            IdfObject("Branch", [
                f"{objname} MainBranch", None,
                "AirLoopHVAC:OutdoorAirSystem", f"{objname} OASystem",
                f"{objname} SupplyInlet", f"{objname} MixedNode",
                "Fan:ConstantVolume", f"{objname} TransportFan",
                f"{objname} MixedNode", f"{objname} SupplyOutlet",
            ]),
            IdfObject("BranchList", [f"{objname} BranchList", f"{objname} MainBranch"]),
            IdfObject("AirLoopHVAC:ZoneSplitter", [
                f"{objname} ZoneSplitter", f"{objname} DemandInlet", f"{objname} PrimaryInlet",
            ]),
            IdfObject("AirLoopHVAC:SupplyPath", [
                f"{objname} SupplyPath", f"{objname} DemandInlet",
                "AirLoopHVAC:ZoneSplitter", f"{objname} ZoneSplitter",
            ]),
            IdfObject("AirLoopHVAC:ZoneMixer", [
                f"{objname} ZoneMixer", f"{objname} DemandOutlet", f"{objname} ZoneReturn",
            ]),
            IdfObject("AirLoopHVAC:ReturnPath", [
                f"{objname} ReturnPath", f"{objname} DemandOutlet",
                "AirLoopHVAC:ZoneMixer", f"{objname} ZoneMixer",
            ]),
            IdfObject("AvailabilityManager:Scheduled", [
                f"{objname} Availability", fan_availability.name,
            ]),
            IdfObject("AvailabilityManagerAssignmentList", [
                f"{objname} AvailabilityManagers",
                "AvailabilityManager:Scheduled", f"{objname} Availability",
            ]),
            IdfObject("AirLoopHVAC", {
                "Name": f"{objname} AirLoop",
                "Availability Manager List Name": f"{objname} AvailabilityManagers",
                "Design Supply Air Flow Rate": qoa,
                "Branch List Name": f"{objname} BranchList",
                "Supply Side Inlet Node Name": f"{objname} SupplyInlet",
                "Demand Side Outlet Node Name": f"{objname} DemandOutlet",
                "Demand Side Inlet Node Names": f"{objname} DemandInlet",
                "Supply Side Outlet Node Names": f"{objname} SupplyOutlet",
            }),
            IdfObject("Sizing:System", {
                "AirLoop Name": f"{objname} AirLoop",
                "Type of Load to Size On": "VentilationRequirement",
                "Design Outdoor Air Flow Rate": qoa,
                "Central Heating Maximum System Air Flow Ratio": 1,
                "Preheat Design Temperature": 7,
                "Preheat Design Humidity Ratio": 0.004,
                "Precool Design Temperature": 12.8,
                "Precool Design Humidity Ratio": 0.008,
                "Central Cooling Design Supply Air Temperature": 14,
                "Central Heating Design Supply Air Temperature": 40,
                "Type of Zone Sum to Use": "NonCoincident",
                "100% Outdoor Air in Cooling": "Yes",
                "100% Outdoor Air in Heating": "Yes",
                "Central Cooling Design Supply Air Humidity Ratio": 0.009,
                "Central Heating Design Supply Air Humidity Ratio": 0.004,
                "Cooling Supply Air Flow Rate Method": "Flow/System",
                "Cooling Supply Air Flow Rate": qoa,
                "Heating Supply Air Flow Rate Method": "Flow/System",
                "Heating Supply Air Flow Rate": qoa,
                "System Outdoor Air Method": "ZoneSum",
            }),
        ]
        return objects

    def to_idf_fan_object(self,
        zone:Zone,
        supply_airflow_rate:int|float|str,
        outdoor_airflow_rate:int|float,
        availability:Schedule,
        ) -> list[IdfObject]:

        name = self.idf_get_objname(zone)
        if self.airflow_type == "constant":
            return [IdfObject("Fan:ConstantVolume", {
                "Name": f"Fan_for_{name}",
                # KICT/MOLIT (2014), Evaluation Method Standardization, pp.114–119.
                "End-Use Subcategory": "EPS_CIRCULATION",
                "Availability Schedule Name": availability.name,
                "Fan Total Efficiency": self.fan_efficiency,
                "Pressure Rise": self.fan_pressure,
                "Maximum Flow Rate": supply_airflow_rate,
                "Motor Efficiency": self.motor_efficiency,
                "Air Inlet Node Name": f"{name} HeatingCoil2Fan Air MiddleNode",
                "Air Outlet Node Name": self.idf_get_airoutletnodename(zone),
            })]

        outdoor_ratio = outdoor_airflow_rate / supply_airflow_rate if isinstance(supply_airflow_rate, (int, float)) else 0
        minimum_ratio = max(0.5, outdoor_ratio)
        fields = {
            "Name": f"Fan_for_{name}",
            # KICT/MOLIT (2014), Evaluation Method Standardization, pp.114–119.
            "End-Use Subcategory": "EPS_CIRCULATION",
            "Availability Schedule Name": availability.name,
            "Air Inlet Node Name": f"{name} HeatingCoil2Fan Air MiddleNode",
            "Air Outlet Node Name": self.idf_get_airoutletnodename(zone),
            "Design Maximum Air Flow Rate": supply_airflow_rate,
            "Speed Control Method": "Discrete",
            "Electric Power Minimum Flow Rate Fraction": 0,
            "Design Pressure Rise": self.fan_pressure,
            "Motor Efficiency": self.motor_efficiency,
            "Motor In Air Stream Fraction": 1,
            "Design Electric Power Consumption": "autosize",
            "Design Power Sizing Method": "TotalEfficiencyAndPressure",
            "Fan Total Efficiency": self.fan_efficiency,
        }
        ratios = (
            (1.0,)
            if minimum_ratio == 1
            else (minimum_ratio, (minimum_ratio + 1) / 2, 1.0)
        )
        fields["Number of Speeds"] = len(ratios)
        for speed, ratio in enumerate(ratios, start=1):
            fields[f"Speed {speed} Flow Fraction"] = ratio
            fields[f"Speed {speed} Electric Power Fraction"] = ratio ** 3

        return [IdfObject("Fan:SystemModel", fields)]

    def to_idf_object(self,
        zone       :Zone,
        for_heating:bool,
        for_cooling:bool,
        availability:None|Schedule=None,
        *,
        outdoor_airflow_rate:int|float,
        fan_availability:Schedule,
        outdoor_air_fraction:Schedule,
        airflow_fraction:float=1.0,
        ) -> tuple[list[IdfObject], list[SupplySystemToIdfPostProcessor]]:

        if len(self.idf_get_units()) > 1:
            raise ValueError("Convert mixed-fuel AHUs through SupplyGroup.")

        if availability is None:
            availability = zone.profile.hvac_availability
        if availability is None:
            availability = Schedule.from_constant("ALLON", 1, type=ScheduleType.ONOFF)

        supply_flow = self.idf_get_airflow_rate(zone, outdoor_airflow_rate, airflow_fraction)
        outdoor_flow = float(outdoor_airflow_rate)
        if isinstance(supply_flow, (int, float)) and outdoor_flow >= supply_flow:
            raise ValueError(
                "A 100% outdoor-air refrigerant AHU requires a dedicated "
                "outdoor-air coil model and explicit performance/sizing inputs. "
                "This VRF-based AHU supports mixed outdoor and return air."
            )

        no_load_flow = supply_flow
        if self.airflow_type == "variable" and isinstance(supply_flow, (int, float)):
            no_load_flow = max(0.5 * supply_flow, outdoor_flow)

        curve_obj = [
            IdfObject("Curve:Cubic", [
                f"Curve_for_{self.idf_get_objname(zone)}:HeatingCapaTemp",
                -3.90708928E-01, 2.61815024E-01, -1.30431603E-02, 1.78131746E-04,
                0.0, 50, 0.5, 1.5, "Temperature", "Dimensionless",
            ]),
            IdfObject("Curve:Linear", [
                f"Curve_for_{self.idf_get_objname(zone)}:HeatingCapaFlow",
                0.8, 0.2, 0.0, 1.5
            ]),
            IdfObject("Curve:Cubic", [
                f"Curve_for_{self.idf_get_objname(zone)}:CoolingCapaTemp",
                5.04547274E-01, 2.88891279E-02, -1.08194187E-05, 1.01359395E-05,
                0.0, 50, 0.5, 1.5, "Temperature", "Dimensionless",
            ]),
            IdfObject("Curve:Linear", [
                f"Curve_for_{self.idf_get_objname(zone)}:CoolingCapaFlow",
                0.8, 0.2, 0.0, 1.5
            ]),
        ]

        component_obj = [
            IdfObject("Coil:Cooling:DX:VariableRefrigerantFlow", {
                "Name": f"CoolingCoil_for_{self.idf_get_objname(zone)}",
                "Availability Schedule Name": availability.name if for_cooling else "ALLOFF",
                "Gross Rated Total Cooling Capacity": "autosize" if for_cooling else 0.1,
                "Gross Rated Sensible Heat Ratio": 0.7,
                "Rated Air Flow Rate": supply_flow,
                "Coil Air Inlet Node": self.idf_get_airinletnodename(zone),
                "Coil Air Outlet Node": f"{self.idf_get_objname(zone)} CoolingCoil2HeatingCoil Air MiddleNode",
                "Cooling Capacity Ratio Modifier Function of Temperature Curve Name": f"Curve_for_{self.idf_get_objname(zone)}:CoolingCapaTemp",
                "Cooling Capacity Modifier Curve Function of Flow Fraction Name": f"Curve_for_{self.idf_get_objname(zone)}:CoolingCapaFlow",
            }),
            IdfObject("Coil:Heating:DX:VariableRefrigerantFlow", {
                "Name": f"HeatingCoil_for_{self.idf_get_objname(zone)}",
                "Availability Schedule": availability.name if for_heating else "ALLOFF",
                "Gross Rated Heating Capacity": "autosize" if for_heating else 0.1,
                "Rated Air Flow Rate": supply_flow,
                "Coil Air Inlet Node": f"{self.idf_get_objname(zone)} CoolingCoil2HeatingCoil Air MiddleNode",
                "Coil Air Outlet Node": f"{self.idf_get_objname(zone)} HeatingCoil2Fan Air MiddleNode",
                "Heating Capacity Ratio Modifier Function of Temperature Curve Name": f"Curve_for_{self.idf_get_objname(zone)}:HeatingCapaTemp",
                "Heating Capacity Modifier Function of Flow Fraction Curve Name": f"Curve_for_{self.idf_get_objname(zone)}:HeatingCapaFlow",
            }),
        ]
        fan_obj = self.to_idf_fan_object(
            zone, supply_flow, outdoor_flow, fan_availability,
        )

        fields = {
            "Zone Terminal Unit Name": self.idf_get_objname(zone),
            "Terminal Unit Availability Schedule": fan_availability.name,
            "Terminal Unit Air Inlet Node Name": self.idf_get_airinletnodename(zone),
            "Terminal Unit Air Outlet Node Name": self.idf_get_airoutletnodename(zone),
            "Cooling Supply Air Flow Rate"   : supply_flow,
            "No Cooling Supply Air Flow Rate": no_load_flow,
            "Heating Supply Air Flow Rate"   : supply_flow,
            "No Heating Supply Air Flow Rate": no_load_flow,
            "Cooling Outdoor Air Flow Rate": 0,
            "Heating Outdoor Air Flow Rate": 0,
            "No Load Outdoor Air Flow Rate": 0,
            "Supply Air Fan Operating Mode Schedule Name": "ALLON",
            "Supply Air Fan Placement": "DrawThrough",
            "Supply Air Fan Object Name": f"Fan_for_{self.idf_get_objname(zone)}",
            **({
                "Cooling Coil Object Type": "Coil:Cooling:DX:VariableRefrigerantFlow",
                "Cooling Coil Object Name": f"CoolingCoil_for_{self.idf_get_objname(zone)}",
            } if for_cooling else {}),
            **({
                "Heating Coil Object Type": "Coil:Heating:DX:VariableRefrigerantFlow",
                "Heating Coil Object Name": f"HeatingCoil_for_{self.idf_get_objname(zone)}",
            } if for_heating else {}),
        }
        if self.airflow_type == "variable":
            fields["Supply Air Fan Object Type"] = "Fan:SystemModel"
        ahu_obj = [IdfObject(self.idf_objtypename, fields)]

        component_obj = _configure_vrf_coils(
            component_obj,
            for_heating=for_heating, for_cooling=for_cooling,
        )

        outdoorair_obj = []
        heatrecovery_obj = []
        if outdoor_flow > 0:
            outdoorair_obj = self.to_idf_outdoorair_object(
                zone, outdoor_flow, fan_availability, outdoor_air_fraction,
            )
            heatrecovery_obj = self.to_idf_heatrecovery_object(
                zone, outdoor_flow, fan_availability,
            )
            postprocessors = [PrimaryAirSystemAppender(self, zone)]
        else:
            postprocessors = [ZoneAirNodeAppender(self, zone)]
        postprocessors.extend([
            ZoneTerminalUnitAppender(self, zone),
            EquipmentListAppender(self, zone),
        ])

        return (
            curve_obj + component_obj + fan_obj + ahu_obj
            + outdoorair_obj + heatrecovery_obj,
            postprocessors,
        )


class Radiator(SupplySystem):
    
    def __init__(self,
        name:str,
        capacity:int|float   ,
        source  :SourceSystem|SourceGroup,
        *,
        radiant_fraction:int|float = 0
        ) -> None:
        
        # user property
        self.name = name
        
        # fundamental properties
        self.capacity = capacity
        self.source   = source
        
        # additional properties
        self.radiant_fraction = radiant_fraction
    
    @property
    def heatable(self) -> bool:
        return True
    
    @property
    def coolable(self) -> bool:
        return False
    
    """ idf-related
    """
    
    @property
    def idf_objtypename(self) -> str:
        if isinstance(self.source, SteamBoiler|SteamSourceGroup):
            return "ZoneHVAC:Baseboard:RadiantConvective:Steam"
        else:
            return "ZoneHVAC:Baseboard:RadiantConvective:Water"
    
    def to_idf_object(self,
        zone       :Zone,
        for_heating:bool,
        for_cooling:bool,
        availability:None|Schedule=None,
        ) -> tuple[list[IdfObject], list[SupplySystemToIdfPostProcessor]]:
        
        if availability is None:
            availability = zone.profile.hvac_availability

        is_steam = isinstance(self.source, SteamBoiler|SteamSourceGroup)
        fluid_name = "Steam" if is_steam else "Water"
        inlet_node_name  = f"{self.idf_get_objname(zone)} {fluid_name} InletNode"
        outlet_node_name = f"{self.idf_get_objname(zone)} {fluid_name} OutletNode"

        obj_radiator = [
            # radiator
            IdfObject(f"{self.idf_objtypename}:Design", {
                "Name": f"DesignOf_{self.idf_get_objname(zone)}",
                "Fraction Radiant": self.radiant_fraction,
            }, ignore_default=False),
            IdfObject(self.idf_objtypename,{
                "Name": self.idf_get_objname(zone),
                "Design Object": f"DesignOf_{self.idf_get_objname(zone)}",
                "Availability Schedule Name": availability.name,
                "Inlet Node Name" : inlet_node_name ,
                "Outlet Node Name": outlet_node_name,
                "Heating Design Capacity": self.capacity if self.capacity is not None else "autosize",
                f"Maximum {fluid_name} Flow Rate": "autosize",
            }),
        ]
        
        if is_steam:
            obj_radiator[0]["Fraction of Radiant Energy Incident on People"] = 0
            obj_radiator[1]["Degree of SubCooling"] = self.source.degree_of_subcooling

        obj_branches = [
            IdfObject("Branch", {
                "Name": self.idf_get_demandbranchname(zone),
                "Component 1 Object Type": self.idf_objtypename,
                "Component 1 Name": self.idf_get_objname(zone),
                "Component 1 Inlet Node Name" : inlet_node_name ,
                "Component 1 Outlet Node Name": outlet_node_name,
            })
        ]
        
        postprocessors = [
            DemandBranchAppender(self, zone),
            EquipmentListAppender(self, zone),
        ]

        return obj_radiator + obj_branches, postprocessors
    
    
class ElectricRadiator(SupplySystem):
    
    def __init__(self,
        name:str,
        capacity:int|float   ,
        *,
        efficiency:int|float=1.0,
        radiant_fraction:int|float = 0,
        ) -> None:
        
        # user property
        self.name = name
        
        # fundamental properties
        self.capacity = capacity
        
        # additional properties
        self.efficiency = efficiency
        self.radiant_fraction = radiant_fraction
    
    @property
    def source(self) -> None:
        return None
    
    @property
    def heatable(self) -> bool:
        return True
    
    @property
    def coolable(self) -> bool:
        return False
    
    """ idf-related
    """
    @property
    def idf_objtypename(self) -> str:
        return "ZoneHVAC:Baseboard:RadiantConvective:Electric"
    
    def to_idf_object(self,
        zone       :Zone,
        for_heating:bool,
        for_cooling:bool,
        availability:None|Schedule=None,
        ) -> tuple[list[IdfObject], list[SupplySystemToIdfPostProcessor]]:
        
        if availability is None:
            availability = zone.profile.hvac_availability
        
        if (not self.heatable and for_heating) or (not self.coolable and for_cooling):
            raise ValueError(
                f"그런건 못해요..."
            )

        obj_radiator = [
            # radiator
            IdfObject(self.idf_objtypename, {
                "Name": self.idf_get_objname(zone),
                "Availability Schedule Name": availability.name,
                "Heating Design Capacity": self.capacity if self.capacity is not None else "autosize",
                "Efficiency": self.efficiency,
                "Fraction Radiant": self.radiant_fraction,
            }, ignore_default=False),
        ]
        
        postprocessors = [
            EquipmentListAppender(self, zone),
        ]
        
        return obj_radiator, postprocessors

class RadiantFloor(SupplySystem):
    
    def __init__(self,
        name  :str,
        source:SourceSystem|SourceGroup,
        *,
        throttling_range:int|float = 2,
        ) -> None:
        
        # user property
        self.name = name
        
        # fundamental properties
        self.source = source
        
        # additional properties
        self.throttling_range = throttling_range
    
    @property
    def heatable(self) -> bool:
        return True
    
    @property
    def coolable(self) -> bool:
        return False
    
    def get_target_surfaces(self, zone:Zone) -> list[Surface]:
        
        RADIANTABLE_MINIMUM_SURFACE_FRACTION = 1E-3
        return [
            surface for surface in zone.floor_surface 
            if surface.area > zone.floor_area * RADIANTABLE_MINIMUM_SURFACE_FRACTION
        ]
    
    """ idf-related
    """

    @property
    def idf_objtypename(self) -> str:
        return "ZoneHVAC:LowTemperatureRadiant:VariableFlow"
    
    def idf_get_upperlayername(self, zone) -> str:
        return f"upper mortar layer for {self.idf_get_objname(zone)}"
    
    def idf_get_lowerlayername(self, zone) -> str:
        return f"lower mortar layer for {self.idf_get_objname(zone)}"
    
    @staticmethod
    def _get_internal_heatsource_layer(construction:Construction):
        return construction.idf_layer_count + 1
    
    def to_idf_object(self,
        zone       :Zone,
        for_heating:bool,
        for_cooling:bool,
        availability:None|Schedule=None,
        ) -> tuple[list[IdfObject], list[SupplySystemToIdfPostProcessor]]:
        
        if availability is None:
            availability = zone.profile.hvac_availability
        
        if (not self.heatable and for_heating) or (not self.coolable and for_cooling):
            raise ValueError(
                f"그런건 못해요..."
            )
            
        target_surfaces = self.get_target_surfaces(zone)
        
        obj_dedicated_materials = [
            Layer(
                self.idf_get_upperlayername(zone),
                Material(
                    f"upper mortar for {self.idf_get_objname(zone)}",
                    1.2, 2000, 840,
                ),
                0.03
            ).to_idf_object(),
            Layer(
                self.idf_get_lowerlayername(zone),
                Material(
                    f"lower mortar for {self.idf_get_objname(zone)}",
                    1.2, 2000, 840,
                ),
                0.01
            ).to_idf_object(),
        ]
        
        obj_internal_heatsources = [
            IdfObject("ConstructionProperty:InternalHeatSource",{
                "Name": f"{surface.name} Internal Heat Source",
                "Construction Name": f"{surface.construction.name}:for:{surface.name}",
                "Thermal Source Present After Layer Number": self._get_internal_heatsource_layer(surface.construction),
                "Temperature Calculation Requested After Layer Number": self._get_internal_heatsource_layer(surface.construction),
                "Dimensions for the CTF Calculation": 1,
                "Tube Spacing": 0.3,
            }, ignore_default=False)
            for surface in target_surfaces
        ]
        
        flow_fractions = [surface.area/sum(surf.area for surf in target_surfaces) for surface in target_surfaces]
        obj_radiant_floor = [
            # surface
            IdfObject("ZoneHVAC:LowTemperatureRadiant:SurfaceGroup",{
                "Name": f"RadiantFloorSurfaceGroup_for_{zone.name}",
                **{
                    f"Surface {idx+1} Name": surface.name                    
                    for idx, surface in enumerate(target_surfaces)
                },
                **{
                    f"Flow Fraction for Surface {idx+1}": fraction                    
                    for idx, fraction in enumerate(flow_fractions)
                },
                
            }),
            # radiant floor
            IdfObject("ZoneHVAC:LowTemperatureRadiant:VariableFlow:Design", {
                "Name": f"DesignOf_{self.idf_get_objname(zone)}",
                "Heating Control Temperature Schedule Name": zone.profile.heating_setpoint.name,
                "Heating Control Throttling Range": self.throttling_range,
                "Setpoint Control Type": "ZeroFlowPower",
            }, ignore_default=False),
            IdfObject(self.idf_objtypename,{
                "Name": self.idf_get_objname(zone),
                "Design Object":f"DesignOf_{self.idf_get_objname(zone)}",
                "Availability Schedule Name": availability.name,
                "Zone Name": zone.name,
                "Surface Name or Radiant Surface Group Name": f"RadiantFloorSurfaceGroup_for_{zone.name}",
                "Maximum Hot Water Flow": "autosize",
                "Heating Water Inlet Node Name" : f"{self.idf_get_objname(zone)} Water InletNode" ,
                "Heating Water Outlet Node Name": f"{self.idf_get_objname(zone)} Water OutletNode",
            }),
        ]
        
        obj_branches = [
            IdfObject("Branch", {
                "Name": self.idf_get_demandbranchname(zone),
                "Component 1 Object Type": self.idf_objtypename,
                "Component 1 Name": self.idf_get_objname(zone),
                "Component 1 Inlet Node Name" : f"{self.idf_get_objname(zone)} Water InletNode" ,
                "Component 1 Outlet Node Name": f"{self.idf_get_objname(zone)} Water OutletNode",
            })
        ]
        
        postprocessors = [
            DemandBranchAppender(self, zone),
            EquipmentListAppender(self, zone),
            RadiantFloorConstructionAppender(self, zone),
        ]
        
        return obj_dedicated_materials + obj_internal_heatsources + obj_radiant_floor + obj_branches, postprocessors


class ElectricRadiantFloor(SupplySystem):
    
    def __init__(self,
        name:str,
        *,
        throttling_range:int|float = 2,
        ) -> None:
        
        # user property
        self.name = name
        
        # additional properties
        self.throttling_range = throttling_range
    
    @property
    def source(self) -> None:
        return None
    
    @property
    def heatable(self) -> bool:
        return True
    
    @property
    def coolable(self) -> bool:
        return False
    
    def get_target_surfaces(self, zone:Zone) -> list[Surface]:
        
        return zone.floor_surface
    
    """ idf-related
    """
    @property
    def idf_objtypename(self) -> str:
        return "ZoneHVAC:LowTemperatureRadiant:Electric"
    
    def idf_get_upperlayername(self, zone) -> str:
        return f"upper mortar layer for {self.idf_get_objname(zone)}"
        
    def idf_get_lowerlayername(self, zone) -> str:
        return f"lower mortar layer for {self.idf_get_objname(zone)}"
    
    @staticmethod
    def _get_internal_heatsource_layer(construction:Construction):    
        return construction.idf_layer_count + 1
    
    def to_idf_object(self,
        zone       :Zone,
        for_heating:bool,
        for_cooling:bool,
        availability:None|Schedule=None,
        ) -> tuple[list[IdfObject], list[SupplySystemToIdfPostProcessor]]:
        
        if availability is None:
            availability = zone.profile.hvac_availability
        
        if (not self.heatable and for_heating) or (not self.coolable and for_cooling):
            raise ValueError(
                f"그런건 못해요..."
            )

        obj_dedicated_materials = [
            Layer(
                self.idf_get_upperlayername(zone),
                Material(
                    f"upper mortar for {self.idf_get_objname(zone)}",
                    1.2, 2000, 840,
                ),
                0.03
            ).to_idf_object(),
            Layer(
                self.idf_get_lowerlayername(zone),
                Material(
                    f"lower mortar for {self.idf_get_objname(zone)}",
                    1.2, 2000, 840,
                ),
                0.01
            ).to_idf_object(),
        ]
        
        obj_internal_heatsources = [
            IdfObject("ConstructionProperty:InternalHeatSource",{
                "Name": f"{surface.name} Internal Heat Source",
                "Construction Name": f"{surface.construction.name}:for:{surface.name}",
                "Thermal Source Present After Layer Number": self._get_internal_heatsource_layer(surface.construction),
                "Temperature Calculation Requested After Layer Number": self._get_internal_heatsource_layer(surface.construction),
                "Dimensions for the CTF Calculation": 1,
                "Tube Spacing": 0.3,
            }, ignore_default=False)
            for surface in self.get_target_surfaces(zone)
        ]
        
        flow_fractions = [surface.area/zone.floor_area for surface in zone.floor_surface]
        obj_radiant_floor = [
            # surface
            IdfObject("ZoneHVAC:LowTemperatureRadiant:SurfaceGroup",{
                "Name": f"RadiantFloorSurfaceGroup_for_{zone.name}",
                **{
                    f"Surface {idx+1} Name": surface.name                    
                    for idx, surface in enumerate(zone.floor_surface)
                },
                **{
                    f"Flow Fraction for Surface {idx+1}": fraction                    
                    for idx, fraction in enumerate(flow_fractions)
                },
                
            }),
            # radiant floor
            IdfObject(self.idf_objtypename,{
                "Name": self.idf_get_objname(zone),
                "Availability Schedule Name": availability.name,
                "Zone Name": zone.name,
                "Surface Name or Radiant Surface Group Name": f"RadiantFloorSurfaceGroup_for_{zone.name}",
                "Setpoint Control Type": "ZeroFlowPower",
                "Heating Throttling Range": self.throttling_range,
                "Heating Setpoint Temperature Schedule Name": zone.profile.heating_setpoint.name,
            }),
        ]
        
        postprocessors = [
            EquipmentListAppender(self, zone),
            RadiantFloorConstructionAppender(self, zone),
        ]
        
        return obj_dedicated_materials + obj_internal_heatsources + obj_radiant_floor, postprocessors

# ---------------------------------------------------------------------------- #
#                               HOT-WATER SYSTEM                               #
# ---------------------------------------------------------------------------- #

class DomesticHotWater:
    
    HEAT_PER_LITER = 40 # Wh/L
    COLD_TEMPERATURE = 10 # °C, NCM Modelling Guide (England, 2026), para. 55
    # EnergyPlus 26.2 WaterUse.cc (calcH2ODensity, ReportWaterUse):
    # density at InitConvTemp (5.05 °C) and Psychrometrics::CPHW, in kg/m3 and J/kgK.
    TARGET_TEMPERATURE = COLD_TEMPERATURE + HEAT_PER_LITER * Unit.HOUR2SEC / (999.898 * Unit.L2M3 * 4180)
    TARGET_TEMPERATURE_SCHEDULE_NAME = "DHW Target Temperature"
    COLDWATER_TEMPERATURE_SCHEDULE_NAME = "DHW Cold Temperature"

    def __init__(self,
        name    :str,
        source  :HotWaterSourceGroup|None=None,
        fraction:float=1.0,
        ) -> None:
        
        # user property
        self.name = name
        self.source = source
        self.fraction = fraction
        
    """ fundamental properties
    """
    
    @property
    def fuel(self) -> str:
        return str(self.__fuel)
    
    @fuel.setter
    @validate_enum(Fuel)
    def fuel(self, value: str) -> None:
        self.__fuel = value
        
    @property
    def efficiency(self) -> int|float:
        return self.__efficiency
    
    @efficiency.setter
    @validate_range(min=math.nextafter(0, math.inf), max=1)
    @validate_type(int, float)
    def efficiency(self, value: int|float) -> None:
        self.__efficiency = value
        
    """ idf-related
    """
    
    def idf_get_objname(self, zone:Zone) -> str:
        return f"{self.name}_for_{zone.name}"
    
    def idf_get_demandbranchname(self, zone:Zone) -> str:
        return f"{self.source.idf_loopname} Demand Main_{self.idf_get_objname(zone)}"
    
    def idf_get_peak_flow_rate(self, zone:Zone) -> float:
        
        peak_flow = zone.profile.hotwater.max * zone.floor_area * self.fraction
        return peak_flow * Unit.L2M3 / Unit.HOUR2SEC
    
    def to_idf_object(self,
        zone:Zone,
        *,
        coldwater_temperature:int|float|None=COLD_TEMPERATURE,
        ) -> list[IdfObject]:
        # EnergyPlus I/O Reference: WaterUse:Equipment and WaterUse:Connections.
        # Blank cold-water schedule uses Site:WaterMainsTemperature (native EPW correlation).
        # https://bigladdersoftware.com/epx/docs/26-2/input-output-reference/group-water-systems.html
        # Stand-alone fixtures receive the target temperature in the demand run.
        name = self.idf_get_objname(zone)
        coldwater_schedule_name = self.COLDWATER_TEMPERATURE_SCHEDULE_NAME if coldwater_temperature is not None else None
        objects = [
            IdfObject("Schedule:Constant", [
                self.TARGET_TEMPERATURE_SCHEDULE_NAME, ScheduleType.TEMPERATURE.idf_objname, self.TARGET_TEMPERATURE,
            ]),
        ]
        if coldwater_temperature is not None:
            objects.append(IdfObject("Schedule:Constant", [
                coldwater_schedule_name, ScheduleType.TEMPERATURE.idf_objname, coldwater_temperature,
            ]))

        objects += [
            IdfObject("WaterUse:Equipment", {
                "Name": name,
                "Peak Flow Rate": self.idf_get_peak_flow_rate(zone),
                "Flow Rate Fraction Schedule Name": zone.profile.hotwater.name,
                "Target Temperature Schedule Name": self.TARGET_TEMPERATURE_SCHEDULE_NAME,
                "Hot Water Supply Temperature Schedule Name": self.TARGET_TEMPERATURE_SCHEDULE_NAME if self.source is None else None,
                "Cold Water Supply Temperature Schedule Name": coldwater_schedule_name,
            }, ignore_default=True),
        ]
        if self.source is not None:
            objects += [
                IdfObject("WaterUse:Connections", {
                    "Name": f"{name} Connections",
                    "Inlet Node Name" : f"{name} InletNode",
                    "Outlet Node Name": f"{name} OutletNode",
                    "Cold Water Supply Temperature Schedule Name": coldwater_schedule_name,
                    "Water Use Equipment 1 Name": name,
                }, ignore_default=True),
                IdfObject("Branch", {
                    "Name": self.idf_get_demandbranchname(zone),
                    "Component 1 Object Type": "WaterUse:Connections",
                    "Component 1 Name": f"{name} Connections",
                    "Component 1 Inlet Node Name" : f"{name} InletNode",
                    "Component 1 Outlet Node Name": f"{name} OutletNode",
                }, ignore_default=True),
            ]
        return objects
    
    def idf_get_outputvariables(self, zones:list[Zone]) -> dict[str, list[str]]:
        # EnergyPlus 26.2 Input Output Reference: WaterUse:Equipment, Boiler:HotWater,
        # HeatPump:PlantLoop:EIR:Heating and DistrictHeating:Water.
        outputs = {"LOAD": []}
        for zone in zones:
            outputs["LOAD"].extend([self.idf_get_objname(zone), "Water Use Equipment Heating Energy"])
        if self.source is None:
            return outputs
        outputs["HEAT"] = []
        # Count solar heat in the shared loop total, without charging any fuel.
        if self.source.collectors:
            outputs["HEAT"].extend(["EMS", f"EPS_SOLAR_{self.source.name}_USED Energy"])
        for index, system in enumerate(self.source.systems):
            if isinstance(system, SolarThermalCollector):
                continue
            name = system.idf_get_objname(self.source, index)
            if isinstance(system, Boiler):
                fuel = system.fuel.value
                heat = "Boiler Heating Energy"
                energy = f"Boiler {fuel} Energy"
                outputs.setdefault(Fuel.ELECTRICITY.value, []).extend([name, "Boiler Ancillary Electricity Energy"])
                if system.fuel != Fuel.ELECTRICITY:
                    outputs.setdefault(fuel, []).extend([name, f"Boiler Ancillary {fuel} Energy"])
            elif isinstance(system, HydronicHeatPump):
                fuel = Fuel.ELECTRICITY.value
                heat = "Heat Pump Load Side Heat Transfer Energy"
                energy = "Heat Pump Electricity Energy"
                if isinstance(system, AirSourceHeatPump):
                    outputs.setdefault(fuel, []).extend([name, "Heat Pump Defrost Electricity Energy"])
            elif isinstance(system, DistrictHeating):
                fuel = "DistrictHeatingWater"
                heat = energy = "District Heating Water Energy"
            else:
                raise ValueError(f"Unsupported hot water source: {system}")
            outputs["HEAT"].extend([name, heat])
            outputs.setdefault(fuel, []).extend([name, energy])
        return outputs
    
    """ representation
    """
    
    def __str__(self) -> str:
        return f"DomesticHotWater {self.name} (fuel: {self.fuel}, eff.:{self.efficiency*Unit.NONE2PRC:.1f}%)"
    
    def __repr__(self) -> str:
        return f"<DomesticHotWater {self.name} at {hex(id(self))}>"
    
    

# ---------------------------------------------------------------------------- #
#                                 OTHER SYSTEMS                                #
# ---------------------------------------------------------------------------- #

class EnergyRecoveryVentilator:
    
    def __init__(self,
        name:str,
        heating_efficiency:int|float,
        cooling_efficiency:int|float,
        airflow_rate:int|float|None=None,
        ) -> None:
        
        self.name = name
        self.heating_efficiency = heating_efficiency
        self.cooling_efficiency = cooling_efficiency
        self.airflow_rate = airflow_rate
        
    @property
    def idf_objtypename(self) -> str:
        return "ZoneHVAC:EnergyRecoveryVentilator"

    def idf_get_objname(self, zone:Zone) -> str:
        return f"{type(self).__name__}_named_{self.name}_for_{zone.name}"

    def idf_get_airinletnodename(self, zone:Zone) -> str:
        return f"{self.idf_get_objname(zone)} Air InletNode"

    def idf_get_airoutletnodename(self, zone:Zone) -> str:
        return f"{self.idf_get_objname(zone)} Air OutletNode"

    @staticmethod
    def get_effectiveness(total_efficiency:float, *, heating:bool) -> tuple[float, float]:
        # ASHRAE Handbook 2020, HVAC Systems and Equipment, Ch.26, p.26.24:
        # membrane plate, sensible 55-75%, latent 25-60%.
        # https://www.ashrae.org/file%20library/technical%20resources/covid-19/si_s20_ch26.pdf#page=24
        # Midpoint ratio, latent/sensible = 0.425/0.65 (modeling assumption).
        ratio = 0.425 / 0.65

        # KS B 6879:2020, Annex B rating conditions (dry/wet bulb, degC).
        # https://standard.go.kr/KSCI/standardIntro/getStandardSearchView.do?ksNo=KSB6879
        # Heating OA 2/0.4, RA 22/13.9; cooling OA 35/24, RA 24/17.
        # At 101.325 kPa, using h=1.006*T+w*(2501+1.86*T):
        # eta_total = a*eta_sensible+b*eta_latent+c*eta_sensible*eta_latent.
        a, b, c = (
            (0.7054235354, 0.2902654539, 0.0043110108) if heating
            else (0.4707003949, 0.5335537298, -0.0042541247)
        )
        coefficient = a + b * ratio
        sensible = min(1.0, 2*total_efficiency / (
            coefficient + math.sqrt(coefficient**2 + 4*c*ratio*total_efficiency)
        ))
        latent = (total_efficiency - a*sensible) / (b + c*sensible)
        return sensible, min(1.0, max(0.0, latent))

    def idf_get_airflow_rate(self, zone:Zone) -> float:
        required = max(0, zone.design_ventilation_flow - zone.design_infiltration_flow)
        return required if self.airflow_rate is None else min(required, self.airflow_rate)

    def idf_get_availability(self, zone:Zone) -> Schedule:
        required = zone.design_ventilation_flow
        flow = self.idf_get_airflow_rate(zone)
        occupant = zone.profile.occupant
        return occupant / occupant.max >= min(1, (flow + zone.design_infiltration_flow) / required)

    def to_idf_object(self, zone:Zone) -> tuple[list[IdfObject], list[SupplySystemToIdfPostProcessor]]:

        name = self.idf_get_objname(zone)
        flow = self.idf_get_airflow_rate(zone)
        availability = self.idf_get_availability(zone)
        availability.name = f"{name} Availability"

        heating_sensible, heating_latent = self.get_effectiveness(self.heating_efficiency, heating=True)
        cooling_sensible, cooling_latent = self.get_effectiveness(self.cooling_efficiency, heating=False)

        outdoor_node = f"{name} Outdoor Air Node"
        supply_node = f"{name} HX Supply OutletNode"
        exhaust_node = f"{name} HX Exhaust OutletNode"
        relief_node = f"{name} Relief Air Node"
        hx_name = f"{name} HeatExchanger"
        supply_fan = f"{name} Supply Fan"
        exhaust_fan = f"{name} Exhaust Fan"

        objects = [
            availability.to_idf_object(),
            IdfObject("OutdoorAir:NodeList", [outdoor_node]),
            IdfObject(self.idf_objtypename, {
                "Name": name,
                "Availability Schedule Name": availability.name,
                "Heat Exchanger Name": hx_name,
                "Supply Air Flow Rate": flow,
                "Exhaust Air Flow Rate": flow,
                "Supply Air Fan Name": supply_fan,
                "Exhaust Air Fan Name": exhaust_fan,
            }),
            IdfObject("HeatExchanger:AirToAir:SensibleAndLatent", {
                "Name": hx_name,
                "Availability Schedule Name": availability.name,
                "Nominal Supply Air Flow Rate": flow,
                "Sensible Effectiveness at 100% Heating Air Flow": heating_sensible,
                "Latent Effectiveness at 100% Heating Air Flow": heating_latent,
                "Sensible Effectiveness at 100% Cooling Air Flow": cooling_sensible,
                "Latent Effectiveness at 100% Cooling Air Flow": cooling_latent,
                "Supply Air Inlet Node Name": outdoor_node,
                "Supply Air Outlet Node Name": supply_node,
                "Exhaust Air Inlet Node Name": self.idf_get_airinletnodename(zone),
                "Exhaust Air Outlet Node Name": exhaust_node,
                "Nominal Electric Power": 0,
                "Supply Air Outlet Temperature Control": "No",
                "Heat Exchanger Type": "Plate",
                "Frost Control Type": "None",
            }, ignore_default=False),
        ]

        # Rated ERV total input: 0.4 W per m3/h (rounded recent procurement/design evidence).
        # https://www.g2b.go.kr/ (exact product-ID procurement and rated-power catalogue matches)
        # Equivalent pressure rise, not actual external static pressure.
        fan_efficiency = 0.85
        electricity_per_flow = 0.4
        fan_pressure = electricity_per_flow * 3600 * fan_efficiency / 2
        for fan_name, inlet, outlet in (
            (supply_fan, supply_node, self.idf_get_airoutletnodename(zone)),
            (exhaust_fan, exhaust_node, relief_node),
        ):
            objects.append(IdfObject("Fan:OnOff", {
                "Name": fan_name,
                "Availability Schedule Name": availability.name,
                "Fan Total Efficiency": fan_efficiency,
                "Pressure Rise": fan_pressure,
                "Maximum Flow Rate": flow,
                "Motor Efficiency": 0.9,
                "Motor In Airstream Fraction": 1.0,
                "Air Inlet Node Name": inlet,
                "Air Outlet Node Name": outlet,
                "End-Use Subcategory": "EPS_CIRCULATION",
            }, ignore_default=False))

        return objects, [
            EquipmentListAppender(self, zone),
            ZoneAirNodeAppender(self, zone),
        ]


class Generator(ABC):

    @abstractmethod
    def to_idf_object(self) -> list[IdfObject]:
        pass
    
class PhotoVoltaicPanel(Generator):
    
    def __init__(self,
        name:str,
        area      :int|float, # m2
        tilt      :int|float, # deg
        azimuth   :int|float, # deg, counter-clockwise from north
        efficiency:int|float, # -
        *,
        effective_area_ratio:int|float=0.7 # ECO2 밀착형 성능계수 (건기연 보고서 체크)
        ) -> None:
        
        # user property
        self.name = name
        
        # fundamental properties
        self.area       = area
        self.tilt       = tilt
        self.azimuth    = azimuth
        self.efficiency = efficiency
        
        # additional properties
        self.effective_area_ratio = effective_area_ratio
        
    """ fundamental properties
    """ 
    
    @property
    def area(self) -> int|float:
        return self.__area
    
    @area.setter
    @validate_range(min=math.nextafter(0, math.inf))
    @validate_type(int, float)
    def area(self, value: int|float) -> None:
        self.__area = value
        
    @property
    def tilt(self) -> int|float:
        return self.__tilt
    
    @tilt.setter
    @validate_range(min=0, max=90)
    @validate_type(int, float)
    def tilt(self, value: int|float) -> None:
        self.__tilt = value
        
    @property
    def azimuth(self) -> int|float:
        return self.__azimuth
    
    @azimuth.setter
    @validate_range(min=0, max=math.nextafter(360, -math.inf))
    def azimuth(self, value: int|float) -> None:
        self.__azimuth = value
        
    @property
    def efficiency(self) -> int|float:
        return self.__efficiency
    
    @efficiency.setter
    @validate_range(min=math.nextafter(0, math.inf), max=1)
    @validate_type(int, float)
    def efficiency(self, value: int|float) -> None:
        self.__efficiency = value
        
    @property
    def effective_area_ratio(self) -> int|float:
        return self.__effective_area_ratio
    
    @effective_area_ratio.setter
    @validate_range(min=math.nextafter(0, math.inf), max=1)
    @validate_type(int, float)
    def effective_area_ratio(self, value: int|float) -> None:
        self.__effective_area_ratio = value
    
    """ idf-related
    """
    
    def to_idf_object(self) -> list[IdfObject]:
        
        # PV panel related
        pv_objs = [
            # surface
            IdfObject("Shading:Site",[
                f"Shading4PVpanel:{self.name}",
                self.azimuth,
                self.tilt,
                0,0,10,
                math.sqrt(self.area),
                math.sqrt(self.area),
            ]),
            # spec
            IdfObject("PhotovoltaicPerformance:Simple",[
                f"Spec4PVpanel:{self.name}",
                self.effective_area_ratio,
                "Fixed", self.efficiency
            ]),
            # panel
            IdfObject("Generator:Photovoltaic",[
                f"PVpanel:{self.name}",
                f"Shading4PVpanel:{self.name}",
                "PhotovoltaicPerformance:Simple",
                f"Spec4PVpanel:{self.name}",
            ], ignore_default=False)
        ]
        
        # Demand related
        demand_objs = [
            IdfObject("ElectricLoadCenter:Generators",[
                f"Generator4PVpanel:{self.name}",
                f"PVpanel:{self.name}"         ,
                "Generator:Photovoltaic"       ,
                1_000_000                      ,
            ]),
            IdfObject("ElectricLoadCenter:Inverter:Simple",[
                f"Inverter4PVpanel:{self.name}",
                "ALLON",
                None    ,
                0       ,
                1       , 
            ]),
            IdfObject("ElectricLoadCenter:Distribution",[
                f"Distribution4PVpanel:{self.name}",
                f"Generator4PVpanel:{self.name}"   ,
                "Baseload",
                1_000_000,
                None, None,
                "DirectCurrentWithInverter",
                f"Inverter4PVpanel:{self.name}"
            ], ignore_default=False),
        ]
        
        return pv_objs + demand_objs
    
    """ representation
    """
    
    def __str__(self) -> str:
        return f"{self.area:.1f}m2 PhotovoltaicPanel {self.name} (tilt={self.tilt:.1f}°, azim.={self.azimuth:.1f}°, eff.={self.efficiency*Unit.NONE2PRC:.1f}%)" 
    

class WindTurbine(Generator):
    """Capacity-normalized wind turbine preset.

    Capacity is the net electrical output in W. The geometry and aerodynamic
    parameters are representative assumptions, not manufacturer specifications.

    Revalidate this preset before supporting other EnergyPlus versions,
    especially the vertical-axis angle and system-efficiency calculations.
    """

    def __init__(
        self,
        name: str,
        capacity: int | float,
        type: str,
    ) -> None:

        self.name = name
        self.capacity = capacity
        self.type = type

    @property
    def capacity(self) -> int | float:
        return self.__capacity

    @capacity.setter
    @validate_type(int, float)
    def capacity(self, value: int | float) -> None:

        if isinstance(value, bool):
            raise TypeError(
                "capacity must be a positive finite number in W."
            )

        if not math.isfinite(value) or value <= 0:
            raise ValueError(
                "capacity must be a positive finite number in W."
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

    def to_idf_object(self) -> list[IdfObject]:

        density = 1.225
        efficiency = 0.835
        rated_wind_speed = 11.0
        number_of_blades = 3

        is_horizontal = self.type == "horizontal"

        tip_speed_ratio = 5.0 if is_horizontal else 3.0
        power_coefficient = 0.25 if is_horizontal else 0.20

        # Representative rotor geometry from the net electrical capacity.
        swept_area = self.capacity / (
            0.5
            * density
            * efficiency
            * power_coefficient
            * rated_wind_speed**3
        )

        if is_horizontal:
            rotor_diameter = math.sqrt(
                4.0 * swept_area / math.pi
            )
        else:
            # Straight-bladed rotor:
            # swept area = D * H, with H/D = 1.5.
            rotor_diameter = math.sqrt(
                swept_area / 1.5
            )

        rotor_speed = (
            60.0
            * tip_speed_ratio
            * rated_wind_speed
            / (math.pi * rotor_diameter)
        )

        turbine_name = f"WindTurbine:{self.name}"
        generator_list_name = f"Generator4WindTurbine:{self.name}"

        turbine_fields = {
            "Name": turbine_name,
            "Availability Schedule Name": "ALLON",
            "Rotor Type": (
                "HorizontalAxisWindTurbine"
                if is_horizontal
                else "VerticalAxisWindTurbine"
            ),
            "Power Control": "VariableSpeedFixedPitch",
            "Rated Rotor Speed": rotor_speed,
            "Rotor Diameter": rotor_diameter,

            # Height used for local wind speed and air density.
            "Overall Height": 10.0,

            "Number of Blades": number_of_blades,

            # EnergyPlus applies system efficiency after the power limit.
            "Rated Power": self.capacity / efficiency,

            "Rated Wind Speed": rated_wind_speed,
            "Cut In Wind Speed": 3.5 if is_horizontal else 3.0,
            "Cut Out Wind Speed": 25.0,
            "Fraction system Efficiency": efficiency,
            "Maximum Tip Speed Ratio": tip_speed_ratio,
        }

        if is_horizontal:

            turbine_fields["Maximum Power Coefficient"] = (
                power_coefficient
            )

        else:

            induced_velocity_ratio = 2.0 / 3.0
            azimuth = math.pi / 6.0
            drag_coefficient = 0.05
            lift_coefficient = 0.9

            angle_of_attack = math.atan(
                induced_velocity_ratio * math.sin(azimuth)
                / (
                    tip_speed_ratio
                    + induced_velocity_ratio * math.cos(azimuth)
                )
            )

            # atan returns radians, but the source multiplies by
            # DegToRadians again before computing force coefficients.
            source_angle = math.radians(angle_of_attack)

            tangential_coefficient = abs(
                lift_coefficient * math.sin(source_angle)
                - drag_coefficient * math.cos(source_angle)
            )

            blade_chord_area = self.capacity / (
                efficiency
                * 0.5
                * density
                * number_of_blades
                * tangential_coefficient
                * tip_speed_ratio
                * (
                    tip_speed_ratio**2
                    + induced_velocity_ratio**2
                )
                * rated_wind_speed**3
            )

            turbine_fields.update({
                "Blade Chord Area": blade_chord_area,
                "Blade Drag Coefficient": drag_coefficient,
                "Blade Lift Coefficient": lift_coefficient,
            })

        # Leave C1-C6 and local mean wind fields blank.
        # Filling the C1-C6 defaults would select a different HAWT model.
        
        turbine_objs = [
            IdfObject(
                "Generator:WindTurbine",
                turbine_fields,
                ignore_default=True,
            ),
        ]
        
        demand_objs = [
            IdfObject(
                "ElectricLoadCenter:Generators",
                [
                    generator_list_name,
                    turbine_name,
                    "Generator:WindTurbine",
                    self.capacity,
                    "ALLON",
                ],
                ignore_default=True,
            ),
            IdfObject(
                "ElectricLoadCenter:Distribution",
                {
                    "Name": f"Distribution4WindTurbine:{self.name}",
                    "Generator List Name": generator_list_name,
                    "Generator Operation Scheme Type": "Baseload",
                    "Electrical Buss Type": "AlternatingCurrent",
                },
                ignore_default=True,
            ),
        ]
        
        return turbine_objs + demand_objs

    def __str__(self) -> str:

        return (
            f"{self.capacity:.1f}W WindTurbine "
            f"{self.name} ({self.type})"
        )
        

class FuelCell(Generator):
    
    # reference conditions
    REFERENCE_AIR_TEMPERATURE    = 15.0    # C
    REFERENCE_AIR_HUMIDITY_RATIO = 0.00638 # kgWater/kgDryAir
    REFERENCE_ELEVATION          = 0.0     # m
    
    # operation assumptions
    MINIMUM_FULL_LOAD_POWER = 0.0 # W
    MINIMUM_PART_LOAD_RATIO = 0.0
    MAXIMUM_PART_LOAD_RATIO = 1.0
    STANDBY_POWER           = 0.0 # W
    ANCILLARY_POWER         = 0.0 # W, net AC performance inputs
    
    # performance curve ranges
    MINIMUM_CURVE_TEMPERATURE = -100.0 # C
    MAXIMUM_CURVE_TEMPERATURE = 100.0  # C
    MINIMUM_CURVE_ELEVATION   = -500.0 # m
    MAXIMUM_CURVE_ELEVATION   = 10000.0 # m
    
    def __init__(self,
        name:str,
        capacity                :int|float, # W, net AC
        electric_efficiency     :int|float, # -, LHV
        heat_recovery_efficiency:int|float, # -, LHV
        ) -> None:
        
        self.name = name
        self.capacity = capacity
        self.electric_efficiency = electric_efficiency
        self.heat_recovery_efficiency = heat_recovery_efficiency
        
    """ fundamental properties
    """
    
    @property
    def capacity(self) -> int|float:
        return self.__capacity
    
    @capacity.setter
    @validate_range(min=math.nextafter(0, math.inf))
    @validate_type(int, float)
    def capacity(self, value:int|float) -> None:
        self.__capacity = value
        
    @property
    def electric_efficiency(self) -> int|float:
        return self.__electric_efficiency
    
    @electric_efficiency.setter
    @validate_range(min=math.nextafter(0, math.inf), max=1)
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
        
    """ idf-related
    """
    
    @property
    def idf_objtypename(self) -> str:
        return "Generator:MicroTurbine"
    
    @property
    def idf_objname(self) -> str:
        return f"FuelCell:{self.name}"
    
    @property
    def idf_outputvariables(self) -> dict[str, tuple[str, str]]:
        return {
            "electricity": (
                self.idf_objname,
                "Generator Produced AC Electricity Energy",
            ),
            "naturalgas": (
                self.idf_objname,
                "Generator NaturalGas HHV Basis Energy",
            ),
            "heat_recovery": (
                "EMS",
                f"Fuel Cell Heat Recovery Energy:{self.name}",
            ),
        }
    
    @staticmethod
    def idf_get_emsname(name:str) -> str:
        
        name = name.replace("_", "__")
        return "".join(
            character
            if character.isascii() and (character.isalnum() or character == "_")
            else f"_{ord(character):x}_"
            for character in name
        )
    
    def to_idf_curve_object(self) -> list[IdfObject]:
        
        return [
            IdfObject("Curve:Biquadratic", {
                "Name": f"PowerCurve4{self.idf_objname}",
                "Coefficient1 Constant": 1,
                "Coefficient2 x": 0,
                "Coefficient3 x**2": 0,
                "Coefficient4 y": 0,
                "Coefficient5 y**2": 0,
                "Coefficient6 x*y": 0,
                "Minimum Value of x": self.MINIMUM_CURVE_TEMPERATURE,
                "Maximum Value of x": self.MAXIMUM_CURVE_TEMPERATURE,
                "Minimum Value of y": self.MINIMUM_CURVE_ELEVATION,
                "Maximum Value of y": self.MAXIMUM_CURVE_ELEVATION,
                "Input Unit Type for X": "Temperature",
                "Input Unit Type for Y": "Distance",
                "Output Unit Type": "Dimensionless",
            }, ignore_default=True),
            IdfObject("Curve:Quadratic", {
                "Name": f"EfficiencyTemperatureCurve4{self.idf_objname}",
                "Coefficient1 Constant": 1,
                "Coefficient2 x": 0,
                "Coefficient3 x**2": 0,
                "Minimum Value of x": self.MINIMUM_CURVE_TEMPERATURE,
                "Maximum Value of x": self.MAXIMUM_CURVE_TEMPERATURE,
                "Input Unit Type for X": "Temperature",
                "Output Unit Type": "Dimensionless",
            }, ignore_default=True),
            IdfObject("Curve:Quadratic", {
                "Name": f"EfficiencyPLRCurve4{self.idf_objname}",
                "Coefficient1 Constant": 1,
                "Coefficient2 x": 0,
                "Coefficient3 x**2": 0,
                "Minimum Value of x": self.MINIMUM_PART_LOAD_RATIO,
                "Maximum Value of x": self.MAXIMUM_PART_LOAD_RATIO,
                "Input Unit Type for X": "Dimensionless",
                "Output Unit Type": "Dimensionless",
            }, ignore_default=True),
        ]
    
    def to_idf_main_object(self) -> list[IdfObject]:
        
        return [
            IdfObject(self.idf_objtypename, {
                "Name": self.idf_objname,
                "Reference Electrical Power Output": self.capacity,
                "Minimum Full Load Electrical Power Output": self.MINIMUM_FULL_LOAD_POWER,
                "Maximum Full Load Electrical Power Output": self.capacity,
                "Reference Electrical Efficiency Using Lower Heating Value": self.electric_efficiency,
                "Reference Combustion Air Inlet Temperature": self.REFERENCE_AIR_TEMPERATURE,
                "Reference Combustion Air Inlet Humidity Ratio": self.REFERENCE_AIR_HUMIDITY_RATIO,
                "Reference Elevation": self.REFERENCE_ELEVATION,
                "Electrical Power Function of Temperature and Elevation Curve Name": f"PowerCurve4{self.idf_objname}",
                "Electrical Efficiency Function of Temperature Curve Name": f"EfficiencyTemperatureCurve4{self.idf_objname}",
                "Electrical Efficiency Function of Part Load Ratio Curve Name": f"EfficiencyPLRCurve4{self.idf_objname}",
                "Fuel Type": "NaturalGas",
                "Fuel Higher Heating Value": THERMAL.NATURALGAS_HIGHER_HEATING_VALUE * Unit.MJ2KJ,
                "Fuel Lower Heating Value": THERMAL.NATURALGAS_LOWER_HEATING_VALUE * Unit.MJ2KJ,
                "Standby Power": self.STANDBY_POWER,
                "Ancillary Power": self.ANCILLARY_POWER,
            }, ignore_default=True),
        ]
        
    def to_idf_output_object(self) -> list[IdfObject]:
        
        ems_name = self.idf_get_emsname(self.idf_objname)
        sensor_name = f"Electricity4{ems_name}"
        program_name = f"HeatRecovery4{ems_name}"
        electricity_key, electricity_variable = self.idf_outputvariables["electricity"]
        heat_variable = self.idf_outputvariables["heat_recovery"][1]
        
        return [
            IdfObject("EnergyManagementSystem:Sensor", [
                sensor_name,
                electricity_key,
                electricity_variable,
            ]),
            IdfObject("EnergyManagementSystem:Program", [
                program_name,
                f"SET HeatRecovery = {sensor_name} * {self.heat_recovery_efficiency} / {self.electric_efficiency}",
            ]),
            IdfObject("EnergyManagementSystem:ProgramCallingManager", [
                f"Report4{ems_name}",
                "EndOfSystemTimestepBeforeHVACReporting",
                program_name,
            ]),
            IdfObject("EnergyManagementSystem:OutputVariable", [
                heat_variable,
                "HeatRecovery",
                "Summed",
                "SystemTimestep",
                program_name,
                "J",
            ]),
        ]
    
    def to_idf_object(self, demand_meter:str|None=None) -> list[IdfObject]:

        demand_objs = [
            IdfObject("ElectricLoadCenter:Generators", [
                f"Generator4{self.idf_objname}",
                self.idf_objname,
                self.idf_objtypename,
                self.capacity,
                "ALLON",
            ], ignore_default=True),

            IdfObject("ElectricLoadCenter:Distribution", {
                "Name": f"Distribution4{self.idf_objname}",
                "Generator List Name": f"Generator4{self.idf_objname}",
                "Generator Operation Scheme Type": "TrackElectrical" if demand_meter is None else "TrackMeter",
                "Generator Track Meter Scheme Meter Name": demand_meter,
                "Electrical Buss Type": "AlternatingCurrent",
            }, ignore_default=True),
        ]

        return (
            self.to_idf_curve_object()
            + self.to_idf_main_object()
            + demand_objs
            + self.to_idf_output_object()
        )
    
    """ representation
    """
    
    def __str__(self) -> str:
        return f"{self.capacity:.1f}W FuelCell {self.name} (electric eff.={self.electric_efficiency*Unit.NONE2PRC:.1f}%, heat recovery eff.={self.heat_recovery_efficiency*Unit.NONE2PRC:.1f}%)"

    
class ElectricStorage(Generator):

    ROUND_TRIP_EFFICIENCY = 0.90
    MINIMUM_SOC = 0.10
    MAXIMUM_SOC = 0.90
    INITIAL_SOC = 0.10
    DEFAULT_DISCHARGE_HOURS = 2.0

    def __init__(self,
        name:str,
        energy_capacity:int|float,      # Wh
        rated_power:int|float|None=None, # W
        ) -> None:

        # user properties
        self.name = name

        # fundamental properties
        self.energy_capacity = energy_capacity
        self.rated_power = rated_power

    """ fundamental properties
    """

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
            return self.default_rated_power(self.energy_capacity)

        return self.__rated_power

    @rated_power.setter
    @validate_range(min=math.nextafter(0, math.inf))
    @validate_type(int, float, allow_none=True)
    def rated_power(self, value:int|float|None) -> None:
        self.__rated_power = value

    @classmethod
    def default_rated_power(cls, energy_capacity:int|float) -> float:

        return (
            energy_capacity
            * (cls.MAXIMUM_SOC - cls.MINIMUM_SOC)
            * math.sqrt(cls.ROUND_TRIP_EFFICIENCY)
            / cls.DEFAULT_DISCHARGE_HOURS
        )

    """ storage aggregation
    """

    @staticmethod
    def combine(name:str, systems:list[ElectricStorage]) -> ElectricStorage:
        """Represent installed systems as one equivalent storage bank."""

        return ElectricStorage(
            name,
            sum(system.energy_capacity for system in systems),
            sum(system.rated_power for system in systems),
        )

    """ idf-related
    """

    def to_idf_object(self) -> list[IdfObject]:

        capacity = self.energy_capacity * Unit.HOUR2SEC
        efficiency = math.sqrt(self.ROUND_TRIP_EFFICIENCY)

        return [
            IdfObject("ElectricLoadCenter:Storage:Simple", {
                "Name": self.name,
                "Availability Schedule Name": "ALLON",
                "Nominal Energetic Efficiency for Charging": efficiency,
                "Nominal Discharging Energetic Efficiency": efficiency,
                "Maximum Storage Capacity": capacity,
                "Maximum Power for Discharging": self.rated_power,
                "Maximum Power for Charging": self.rated_power,
                "Initial State of Charge": capacity * self.INITIAL_SOC,
            }, ignore_default=True),

            IdfObject("ElectricLoadCenter:Distribution", {
                "Name": f"Distribution4ESS:{self.name}",
                "Generator Operation Scheme Type": "Baseload",
                "Electrical Buss Type": "AlternatingCurrentWithStorage",
                "Electrical Storage Object Name": self.name,
                "Storage Operation Scheme": "TrackFacilityElectricDemandStoreExcessOnSite",
                "Maximum Storage State of Charge Fraction": self.MAXIMUM_SOC,
                "Minimum Storage State of Charge Fraction": self.MINIMUM_SOC,
            }, ignore_default=True),
        ]

    """ representation
    """

    def __str__(self) -> str:
        return (
            f"{self.energy_capacity:.1f}Wh {self.rated_power:.1f}W "
            f"ElectricStorage {self.name}"
        )
    


# ---------------------------------------------------------------------------- #
#                         HVAC DESIGN CAPACITY SIZING                          #
# ---------------------------------------------------------------------------- #

# IDF rated capacity field, EIO Design Size description.
PLANT_CAPACITY = {
    'Boiler:HotWater': ('Nominal Capacity', 'Nominal Capacity'),
    'Boiler:Steam': ('Nominal Capacity', 'Nominal Capacity'),
    'Chiller:Electric:EIR': ('Reference Capacity', 'Reference Capacity'),
    'Chiller:Absorption': ('Nominal Capacity', 'Nominal Capacity'),
    'Chiller:Absorption:Indirect': ('Nominal Capacity', 'Nominal Capacity'),
    'ChillerHeater:Absorption:DirectFired': ('Nominal Cooling Capacity', 'Nominal Cooling Capacity'),
    'HeatPump:PlantLoop:EIR:Heating': ('Reference Capacity', 'Nominal Capacity'),
    'HeatPump:PlantLoop:EIR:Cooling': ('Reference Capacity', 'Nominal Capacity'),
    'HeatPump:WaterToWater:EquationFit:Heating': ('Reference Heating Capacity', 'Nominal Capacity'),
    'HeatPump:WaterToWater:EquationFit:Cooling': ('Reference Cooling Capacity', 'Nominal Capacity'),
    'DistrictHeating:Water': ('Nominal Capacity', 'Nominal Capacity'),
    'DistrictCooling': ('Nominal Capacity', 'Nominal Capacity'),
}
DIRECT_HEATING_TYPES = (
    'ZoneHVAC:Baseboard:Convective:Electric', 'ZoneHVAC:Baseboard:Convective:Water',
    'ZoneHVAC:Baseboard:RadiantConvective:Electric', 'ZoneHVAC:Baseboard:RadiantConvective:Water',
    'ZoneHVAC:Baseboard:RadiantConvective:Steam', 'ZoneHVAC:LowTemperatureRadiant:Electric',
)


def _field(obj, name, default=None):
    return obj[name] if name in obj.allowed_keys and obj[name] is not None else default


def _auto(value):
    return isinstance(value, str) and value.casefold() == 'autosize'


def _positive(value):
    return isinstance(value, (int, float)) and math.isfinite(value) and value > 0


def _name(obj):
    return _field(obj, 'Name', _field(obj, 'Zone Terminal Unit Name'))


def _numbered(obj, template):
    i = 1
    while template.format(i) in obj.allowed_keys:
        value = _field(obj, template.format(i))
        if value is None:
            break
        yield i, value
        i += 1


def _find_idf_object(idf:IDF, kind:str, name:str) -> IdfObject|None:

    if not kind or not name or kind not in idf.allowed_keys:
        return None
    field = "Zone Terminal Unit List Name" if kind == "ZoneTerminalUnitList" else "Name"
    return next((
        obj for obj in idf[kind]
        if str(_field(obj, field, _name(obj))).casefold() == str(name).casefold()
    ), None)


def _copy_idf(idf:IDF) -> IDF:

    # Copy IDF objects; retain the installed IDD schema.
    copied = IDF(idf.version, ensure_validity=False, create_required=False)
    for objects in idf.values():
        for obj in objects:
            copied.append(deepcopy(obj), ignore_duplicated=False)
    return copied


def _component_size(data:dict|None, kind:str, name:str, description:str,
                    unit:str, prefixes:tuple[str,...]) -> float|None:

    if data is None:
        return None
    components = data.get("components", {})
    key = (kind.casefold(), name.casefold())
    field = (description + (f" [{unit}]" if unit else "")).casefold()
    return next((
        components[(*key, prefix.casefold() + field)]
        for prefix in prefixes
        if components.get((*key, prefix.casefold() + field)) is not None
    ), None)


def allocate_shares(values: list[float | None]) -> list[float]:
    """Each fixed entry is a fraction of the full design capacity. None=Auto.

    Auto units serve at least the equal share, or the residual design load if
    more is needed. Existing positive fixed capacities are never changed.
    The total is at least one, not necessarily exactly one (installed reserve).
    """
    n = len(values)
    if n == 0 or any(v is not None and not _positive(v) for v in values):
        raise ValueError('Capacity shares must be positive, or None for Autosize.')
    m = sum(v is None for v in values)
    if not m:
        return list(values)
    fixed = sum(v for v in values if v is not None)
    auto = max(1/n, (1-fixed)/m)
    return [auto if v is None else v for v in values]


@dataclass(frozen=True)
class CapacityMember:
    kind: str
    name: str
    capacity: str
    description: str
    mode: str
    value: float | str
    factor: float = 1.0
    terminal_kind: str | None = None
    terminal_name: str | None = None

    @property
    def autosized(self):
        return _auto(self.value)


@dataclass(frozen=True)
class CapacityGroup:
    level: str
    name: str
    mode: str
    members: tuple[CapacityMember, ...]


class EnergyPlusAutosizer:

    def __init__(self, idf: IDF, refrigerant_groups=()):
        self.idf = idf
        self.refrigerant_groups = tuple(group for group in refrigerant_groups if group.requires_capacity_sizing)
        self.deferred = []
        self.source_limits = self._fixed_source_limits()
        self.zone_shares = {}
        self.groups = self._plant_groups() + self._zone_groups()
        self.changes = []
        self.skipped = []
        self.sizing_data = None

    @property
    def requires_sizing(self):
        return (
            bool(self.refrigerant_groups or any(g.level == "plant" or len(g.members)>1 for g in self.groups) or EnergyPlusAirflowSizer(self.idf).targets)
            and bool(len(self.idf["SimulationControl"]))
            and _field(self.idf["SimulationControl"][0], "Run Simulation for Weather File Run Periods", "No") == "Yes"
        )

    def _fixed_source_limits(self):
        """Nominal capacity budget and actual connected terminal keys."""
        limits = {}
        vrf_counts = Counter()
        for source in self.idf["AirConditioner:VariableRefrigerantFlow"]:
            terminals = _find_idf_object(self.idf, "ZoneTerminalUnitList", source["Zone Terminal Unit List Name"])
            if terminals is None:
                continue
            vrf_counts.update(n for _, n in _numbered(terminals, "Zone Terminal Unit Name {}"))
            for mode, field in (("Heating", "Gross Rated Heating Capacity"), ("Cooling", "Gross Rated Total Cooling Capacity")):
                capacity = _field(source, field)
                if _positive(capacity):
                    keys = {("ZoneHVAC:TerminalUnit:VariableRefrigerantFlow", n, mode)
                            for _, n in _numbered(terminals, "Zone Terminal Unit Name {}")}
                    limits[(source["Heat Pump Name"], mode)] = (capacity, keys)

        limits = {k: v for k, v in limits.items() if all(vrf_counts[n] == 1 for _, n, _ in v[1])}

        def components(loop, side):
            bl = _find_idf_object(self.idf, "BranchList", _field(loop, side + " Side Branch List Name"))
            if bl is None:
                return []
            return [(kind, _field(branch, f"Component {i} Name"))
                    for _, name in _numbered(bl, "Branch {} Name")
                    for branch in [_find_idf_object(self.idf, "Branch", name)] if branch is not None
                    for i, kind in _numbered(branch, "Component {} Object Type")
                    if not kind.startswith(("Pipe:", "Pump:"))]

        for loop in self.idf["PlantLoop"]:
            supply, demand = components(loop, "Plant"), components(loop, "Demand")
            # Storage, heat exchangers, service-water and unknown topology are not
            # an exclusive fixed source budget for these zone terminals.
            if not supply or not demand or any(kind not in PLANT_CAPACITY for kind, _ in supply):
                continue
            objects = [_find_idf_object(self.idf, kind, name) for kind, name in supply]
            capacities = [_field(obj, PLANT_CAPACITY[kind][0]) if obj is not None else None
                          for obj, (kind, _) in zip(objects, supply)]
            if not all(_positive(c) for c in capacities):
                continue
            modes = {"Cooling" if "Chiller" in kind or kind.endswith(":Cooling") or kind == "DistrictCooling"
                     else "Heating" for kind, _ in supply}
            if len(modes) != 1:
                continue
            mode = modes.pop()
            limits[(_name(loop), mode)] = (sum(capacities), {(kind, name, mode) for kind, name in demand})
        return limits

    @staticmethod
    def _terminal_key(member):
        if member.terminal_kind == "ZoneHVAC:TerminalUnit:VariableRefrigerantFlow":
            return member.terminal_kind, member.terminal_name, member.mode
        return member.kind, member.name, member.mode

    def _source_shares(self, data):
        """Allocate each fixed source budget once across its eligible terminal load."""
        groups = [g for g in self.groups if g.level == "zone"]
        base, demand, members = {}, {}, {}
        for group in groups:
            total = data["zones"].get((group.name.casefold(), group.mode.casefold()))
            if not _positive(total):
                continue
            shares = allocate_shares([None if m.autosized else float(m.value)/total for m in group.members])
            for member, share in zip(group.members, shares):
                key = self._terminal_key(member)
                full = self._design_capacity(data, member) if member.terminal_kind == "ZoneHVAC:TerminalUnit:VariableRefrigerantFlow" else total
                if _positive(full):
                    base[key] = share
                    demand[key] = full * share
                    members[key] = member

        effective = dict(base)
        constrained, headroom = set(), {}
        for source, (capacity, keys) in self.source_limits.items():
            # Every connected terminal must be accounted for, otherwise do not
            # apportion a shared source to only the known subset.
            if not keys or not keys <= demand.keys() or keys & constrained:
                continue
            fixed = sum(demand[k] for k in keys if not members[k].autosized)
            auto = sum(demand[k] for k in keys if members[k].autosized)
            if auto <= 0:
                continue
            ratio = min(1., max(0., capacity-fixed)/auto)
            for key in keys:
                constrained.add(key)
                if members[key].autosized:
                    effective[key] *= ratio
            if capacity > fixed + auto:
                headroom[source] = (capacity - fixed - auto, keys)

        # First allow the unrestricted Auto peers to cover the residual. If
        # all peers are fixed-source, use available source headroom instead.
        requests = {}
        for group in groups:
            keys = [self._terminal_key(m) for m in group.members]
            if not all(k in base for k in keys):
                continue
            flexible = [k for k, m in zip(keys, group.members) if m.autosized and k not in constrained]
            residual = max(0., 1-sum(effective[k] for k in keys))
            if flexible:
                for k in flexible:
                    effective[k] += residual/len(flexible)
            else:
                available = [k for k in keys if members[k].autosized and any(k in ks for _, ks in headroom.values())]
                for k in available:
                    requests[k] = residual/len(available)

        # A shared fixed-source headroom is consumed at most once.
        for capacity, keys in headroom.values():
            requested = sum(requests.get(k, 0)*demand[k]/base[k] for k in keys)
            if requested > 0:
                factor = min(1., capacity/requested)
                for k in keys:
                    effective[k] += requests.get(k, 0)*factor

        result = {}
        for group in groups:
            keys = [self._terminal_key(m) for m in group.members]
            if all(k in base for k in keys):
                # Do not shrink a terminal merely because the upstream heat
                # source is smaller. This preserves native UA/airflow sizing.
                # The source itself limits delivered heat.
                result[(group.name, group.mode)] = [max(base[k], effective[k]) for k in keys]
        return result

    def _plant_groups(self):
        groups = []
        for loop in self.idf['PlantLoop']:
            scheme = _find_idf_object(self.idf, 'PlantEquipmentOperationSchemes', _field(loop, 'Plant Equipment Operation Scheme Name'))
            if scheme is None:
                continue
            # The operation scheme must describe the same peer set for every
            # load range. Ice storage is independently setpoint-controlled.
            sets = {'Heating': [], 'Cooling': []}
            for i, kind in _numbered(scheme, 'Control Scheme {} Object Type'):
                if kind not in ('PlantEquipmentOperation:HeatingLoad', 'PlantEquipmentOperation:CoolingLoad'):
                    sets = {}
                    break
                mode = 'Heating' if kind.endswith('HeatingLoad') else 'Cooling'
                op = _find_idf_object(self.idf, kind, _field(scheme, f'Control Scheme {i} Name'))
                if op is None:
                    sets = {}
                    break
                for _, listname in _numbered(op, 'Range {} Equipment List Name'):
                    eq = _find_idf_object(self.idf, 'PlantEquipmentList', listname)
                    if eq is None:
                        sets = {}
                        break
                    sets[mode].append(frozenset((t, _field(eq, f'Equipment {j} Name')) for j,t in _numbered(eq,'Equipment {} Object Type')))
                if not sets:
                    break
            for mode, peer_sets in sets.items():
                if not peer_sets or len(peer_sets[0]) < 2 or any(s != peer_sets[0] for s in peer_sets):
                    continue
                members = []
                for kind, name in sorted(peer_sets[0]):
                    obj = _find_idf_object(self.idf, kind, name)
                    if kind not in PLANT_CAPACITY or obj is None:
                        members = []
                        break
                    if (mode=='Heating' and ('Chiller' in kind or kind.endswith(':Cooling') or kind=='DistrictCooling')) or (mode=='Cooling' and ('Boiler' in kind or kind.endswith(':Heating') or kind.startswith('DistrictHeating'))):
                        members=[]
                        break
                    field, desc = PLANT_CAPACITY[kind]
                    val = _field(obj, field)
                    factor = _field(obj, 'Sizing Factor', 1.0)
                    if not (_auto(val) or _positive(val)) or not _positive(factor):
                        members = []
                        break
                    members.append(CapacityMember(kind,name,field,desc,mode,val,float(factor)))
                if not members or not any(m.autosized for m in members):
                    continue
                # Existing equal split among all-Auto equipment needs no pre-pass.
                if all(m.autosized for m in members) and math.isclose(sum(m.factor for m in members),1,rel_tol=1e-6):
                    continue
                # An explicitly non-uniform sizing factor is an intentional design input.
                factored = [m.factor for m in members if 'Sizing Factor' in _find_idf_object(self.idf, m.kind,m.name).allowed_keys]
                if factored and not all(math.isclose(f,1/len(members),rel_tol=1e-6) or math.isclose(f,1,rel_tol=1e-6) for f in factored):
                    continue
                groups.append(CapacityGroup('plant',_name(loop),mode,tuple(members)))
        return groups

    def _primary_air_terminal(self, obj):
        # Only the inlet-side mixer generated for a VRF AHU is a ventilation
        # connection, not an independent conditioning device.
        if _field(obj, "Air Terminal Object Type") != "AirTerminal:SingleDuct:Mixer":
            return False
        mixer = _find_idf_object(self.idf, "AirTerminal:SingleDuct:Mixer", _field(obj, "Air Terminal Name"))
        if mixer is None or _field(mixer, "Mixer Connection Type") != "InletSide":
            return False
        name = _field(mixer, "ZoneHVAC Unit Object Name")
        if _field(mixer, "ZoneHVAC Unit Object Type") != "ZoneHVAC:TerminalUnit:VariableRefrigerantFlow" or not name:
            return False
        prefix = f"PrimaryAir_for_{name}"
        if _name(obj) != f"{prefix} ADU" or _name(mixer) != f"{prefix} InletMixer":
            return False
        loop = _find_idf_object(self.idf, "AirLoopHVAC", f"{prefix} AirLoop")
        if loop is None:
            return False
        branchlist = _find_idf_object(self.idf, "BranchList", _field(loop, "Branch List Name"))
        if branchlist is None:
            return False
        branches = [_find_idf_object(self.idf, "Branch", n) for _, n in _numbered(branchlist, "Branch {} Name")]
        return bool(branches) and all(
            branch is not None and all(
                kind in ("AirLoopHVAC:OutdoorAirSystem", "Fan:ConstantVolume")
                for _, kind in _numbered(branch, "Component {} Object Type")
            )
            for branch in branches
        )

    def _zone_member(self, kind, name, mode, obj):
        
        if kind in ("ZoneHVAC:EnergyRecoveryVentilator", "ZoneHVAC:IdealLoadsAirSystem"):
            return None, True

        if kind == "ZoneHVAC:AirDistributionUnit" and self._primary_air_terminal(obj):
            return None, True
        if kind in DIRECT_HEATING_TYPES or kind == 'ZoneHVAC:LowTemperatureRadiant:VariableFlow':
            if mode == 'Cooling' and kind != 'ZoneHVAC:LowTemperatureRadiant:VariableFlow':
                return None, True
            field = mode+' Design Capacity'
            val = _field(obj,field)
            if val is None or val == 0:
                return None, True
            if not (_auto(val) or _positive(val)):
                return None, False
            method = _field(obj,mode+' Design Capacity Method',mode+'DesignCapacity')
            if method != mode+'DesignCapacity':
                return None, False
            return CapacityMember(kind,name,field,field,mode,val), True
        if kind == 'ZoneHVAC:TerminalUnit:VariableRefrigerantFlow':
            # Native autosize airflow is reconciled after Q1 in EnergyPlusAirflowSizer.
            if any(_field(obj,f,0) != 0 for f in ('Cooling Outdoor Air Flow Rate','Heating Outdoor Air Flow Rate','No Cooling Supply Air Flow Rate','No Heating Supply Air Flow Rate')) and not _auto(_field(obj, "Cooling Supply Air Flow Rate")):
                return None, False
            coilkind = _field(obj,mode+' Coil Object Type')
            coilname = _field(obj,mode+' Coil Object Name')
            if not coilkind or not coilname:
                return None, True
            coil = _find_idf_object(self.idf, coilkind,coilname)
            if coil is None or coilkind not in ('Coil:Heating:DX:VariableRefrigerantFlow','Coil:Cooling:DX:VariableRefrigerantFlow'):
                return None, False
            field = 'Gross Rated Heating Capacity' if mode=='Heating' else 'Gross Rated Total Cooling Capacity'
            val = _field(coil,field)
            if not _auto(val):
                # Rated DX capacity is not directly comparable to design sensible load.
                return None, False
            return CapacityMember(coilkind,coilname,field,field,mode,val,1,kind,name), True
        if kind == 'ZoneHVAC:FourPipeFanCoil':
            cold = mode == 'Cooling'
            water = _field(obj,'Maximum Cold Water Flow Rate' if cold else 'Maximum Hot Water Flow Rate')
            if water == 0:
                return None, True
            if not _auto(water):
                return None, False
            ck = _field(obj,mode+' Coil Object Type')
            cn = _field(obj,mode+' Coil Name')
            if not _find_idf_object(self.idf, ck,cn):
                return None, False
            return CapacityMember(ck,cn,'','',mode,'autosize',1,kind,name), True
        # Unknown equipment can serve this load; do not size its peers independently.
        return None, False

    def _zone_groups(self):
        groups = []
        for connection in self.idf['ZoneHVAC:EquipmentConnections']:
            zone = _field(connection,'Zone Name')
            eq = _find_idf_object(self.idf, 'ZoneHVAC:EquipmentList',_field(connection,'Zone Conditioning Equipment List Name'))
            if eq is None:
                continue
            for mode in ('Heating','Cooling'):
                members = []
                availabilities = []
                reasons = []
                active = 0
                seq = 'Heating or No-Load Sequence' if mode=='Heating' else 'Cooling Sequence'
                for i,kind in _numbered(eq,'Zone Equipment {} Object Type'):
                    name=_field(eq,f'Zone Equipment {i} Name')
                    obj=_find_idf_object(self.idf, kind,name)
                    if _field(eq,f'Zone Equipment {i} {seq}',0)==0:
                        continue
                    sched=_field(eq,f'Zone Equipment {i} Sequential {mode} Fraction Schedule Name')
                    if isinstance(sched,str) and sched.casefold()=='alloff':
                        continue
                    if obj is None:
                        active+=1
                        reasons.append(name or kind)
                        continue
                    member,valid=self._zone_member(kind,name,mode,obj)
                    if not valid:
                        active+=1
                        reasons.append(kind+': '+name)
                        continue
                    if member:
                        active+=1
                        # Conditioning-coil availability, not ventilation-fan availability.
                        mode_obj=_find_idf_object(self.idf, member.kind,member.name) if member.terminal_kind else obj
                        availabilities.append(str(_field(mode_obj,'Availability Schedule Name',_field(mode_obj,'Availability Schedule',_field(obj,'Availability Schedule Name',_field(obj,'Terminal Unit Availability Schedule','ALLON'))))).casefold())
                        if member.terminal_kind:
                            spec=_find_idf_object(self.idf, 'DesignSpecification:ZoneHVAC:Sizing',_field(obj,'Design Specification ZoneHVAC Sizing Object Name'))
                            if spec is not None:
                                method=_field(spec,mode+' Design Capacity Method','None')
                                if method not in ('None',mode+'DesignCapacity') or (method==mode+'DesignCapacity' and not _auto(_field(spec,mode+' Design Capacity'))):
                                    reasons.append('explicit capacity sizing: '+name)
                                    continue
                        members.append(member)
                if len(set(availabilities))>1:
                    reasons.append('different availability schedules')
                if active>1 and reasons:
                    self.deferred.append((zone,mode,tuple(reasons)))
                if not reasons and members and (
                    len(members)>1 and any(m.autosized for m in members)
                    or any(self._terminal_key(m) in keys for _, keys in self.source_limits.values() for m in members)
                ):
                    groups.append(CapacityGroup('zone',zone,mode,tuple(members)))
        return groups

    def to_sizing_idf(self):
        copy = _copy_idf(self.idf)
        sc=copy['SimulationControl'][0]
        sc['Run Simulation for Sizing Periods']='No'
        sc['Run Simulation for Weather File Run Periods']='No'
        return copy

    def _design_capacity(self, data, m):
        # EnergyPlus 26.2 I/O Reference: Component Sizing Information (.eio).
        return _component_size(data, m.kind, m.name, m.description, "W", ("design size ",))

    def _apply_plant(self, group, data):
        full=[]
        for m in group.members:
            d=self._design_capacity(data,m)
            if not _positive(d):
                self.skipped.append((group.name,group.mode,'missing EP design capacity: '+m.name))
                return
            full.append(d/m.factor)
        shares=allocate_shares([None if m.autosized else float(m.value)/d for m,d in zip(group.members,full)])
        final=[s*d if m.autosized else float(m.value) for m,d,s in zip(group.members,full,shares)]
        if all(not m.autosized or math.isclose(v,self._design_capacity(data,m),rel_tol=1e-6,abs_tol=1e-5) for m,v in zip(group.members,final)):
            return
        for m,v,s in zip(group.members,final,shares):
            obj=_find_idf_object(self.idf, m.kind,m.name)
            if m.autosized:
                obj[m.capacity]=v
                if m.kind.startswith('HeatPump:WaterToWater:EquationFit:'):
                    obj['Reference '+m.mode+' Power Consumption']=v/obj['Reference Coefficient of Performance']
            if 'Sizing Factor' in obj.allowed_keys:
                obj['Sizing Factor']=s/sum(shares)
            self.changes.append((group.level,group.name,group.mode,m.kind,m.name,m.value,v))

    def _apply_zone(self,group,data):
        # EnergyPlus 26.2 I/O Reference: Sizing:Zone and DesignSpecification:ZoneHVAC:Sizing.
        total=data['zones'].get((group.name.casefold(),group.mode.casefold()))
        if not _positive(total):
            self.skipped.append((group.name,group.mode,'missing EP zone design capacity'))
            return
        shares = self.zone_shares.get((group.name, group.mode))
        if shares is None:
            shares = allocate_shares([None if m.autosized else float(m.value)/total for m in group.members])
        vrf_sizes={}
        for m in group.members:
            if m.terminal_kind!='ZoneHVAC:TerminalUnit:VariableRefrigerantFlow':
                continue
            capacity=self._design_capacity(data,m)
            prefix=(m.kind.casefold(),m.name.casefold())
            flow=data['components'].get((*prefix,'user-specified rated air flow rate [m3/s]'),data['components'].get((*prefix,'design size rated air flow rate [m3/s]')))
            terminal=_find_idf_object(self.idf, m.terminal_kind,m.terminal_name)
            fan=_find_idf_object(self.idf, _field(terminal,'Supply Air Fan Object Type'),_field(terminal,'Supply Air Fan Object Name'))
            fan_field = "Design Maximum Air Flow Rate" if fan is not None and "Design Maximum Air Flow Rate" in fan.allowed_keys else "Maximum Flow Rate"
            if not _positive(capacity) or not _positive(flow) or fan is None or fan_field not in fan.allowed_keys:
                self.skipped.append((group.name,group.mode,'missing linked VRF coil sizing data'))
                return
            vrf_sizes[m.name] = (capacity, flow, terminal, fan, fan_field)
        for m,share in zip(group.members,shares):
            if not m.autosized or math.isclose(share,1,rel_tol=1e-6):
                continue
            obj=_find_idf_object(self.idf, m.kind,m.name)
            if not m.terminal_kind:
                obj[m.capacity]=total*share
                self.changes.append((group.level,group.name,group.mode,m.kind,m.name,m.value,total*share))
            elif m.name in vrf_sizes:
                capacity, flow, terminal, fan, fan_field = vrf_sizes[m.name]
                obj[m.capacity]=capacity*share
                obj['Rated Air Flow Rate']=flow*share
                terminal[m.mode+' Supply Air Flow Rate']=flow*share
                # Fixed fan size cannot be less than either mode's nominal flow.
                mode_flows=[_field(terminal,mode+' Supply Air Flow Rate',0) for mode in ('Heating','Cooling')]
                fan[fan_field] = "autosize" if any(_auto(v) for v in mode_flows) else max(mode_flows)
                self.changes.append((group.level,group.name,group.mode,m.kind,m.name,m.value,capacity*share))
            else:
                terminal=_find_idf_object(self.idf, m.terminal_kind,m.terminal_name)
                field='Design Specification ZoneHVAC Sizing Object Name'
                spec=_find_idf_object(self.idf, 'DesignSpecification:ZoneHVAC:Sizing',_field(terminal,field))
                if spec is None:
                    name='Autosizing_for_'+m.terminal_name
                    spec=IdfObject('DesignSpecification:ZoneHVAC:Sizing',{'Name':name,
                        'Cooling Supply Air Flow Rate Method':'None',
                        'Heating Supply Air Flow Rate Method':'None',
                        'No Load Supply Air Flow Rate Method':'None'})
                    self.idf.append(spec)
                    terminal[field]=name
                spec[m.mode+' Design Capacity Method']='FractionOfAutosized'+m.mode+'Capacity'
                spec['Fraction of Autosized '+m.mode+' Design Capacity']=share
                fixed_flow=_field(terminal,'Maximum Supply Air Flow Rate')
                if _positive(fixed_flow):
                    # Explicitly preserve the fixed fan flow: "None" otherwise lets
                    # EP size the coil on zone airflow instead of the AHU airflow.
                    for mode in ('Cooling','Heating','No Load'):
                        spec[mode+' Supply Air Flow Rate Method']='SupplyAirFlowRate'
                        spec[mode+' Supply Air Flow Rate']=fixed_flow
                elif _auto(fixed_flow) and _field(terminal,'Maximum Outdoor Air Flow Rate',0)==0:
                    af=m.mode+' Supply Air Flow Rate Method'
                    if _field(spec,af,'None') in ('None','SupplyAirFlowRate'):
                        spec[af]='FractionOfAutosized'+m.mode+'Airflow'
                        field='Cooling Fraction of Autosized Cooling Supply Air Flow Rate' if m.mode=='Cooling' else 'Heating Fraction of Heating Supply Air Flow Rate'
                        spec[field]=share
                # Fixed supply and outdoor airflow of AHUs is preserved.
                self.changes.append((group.level,group.name,group.mode,m.terminal_kind,m.terminal_name,'autosize_fraction',share))

    def prepare(self, weather, *, ep_dir=None, force=False) -> IDF:
        """Calculate/reallocate in a private IDF copy; never mutate the caller."""
        if not self.requires_sizing and not force:
            return self.idf

        def valid(result):
            return result.sizing is not None and result.err is not None and (
                not any(row['type'] in ('Severe', 'Fatal') for row in result.err)
            )

        sizing_idf = self.to_sizing_idf()
        first = sizing_idf.run(weather, ep_dir=ep_dir, verbose=False, as_dataframe=False)
        if not valid(first):
            warnings.warn('Autosize capacity sharing skipped: sizing failed or incomplete.')
            self.skipped.append(('all','all','initial sizing failed or incomplete'))
            if self.refrigerant_groups:
                fallback = _copy_idf(self.idf)
                for group in self.refrigerant_groups:
                    group.apply_capacity_sizing(fallback, None, self.changes, self.skipped)
                warnings.warn('Refrigerant group sizing unavailable; fixed capacity retained.')
                return fallback
            return self.idf
        resized = EnergyPlusAutosizer(sizing_idf)
        airflow = EnergyPlusAirflowSizer(sizing_idf)
        zone_data = airflow.apply(first.sizing)
        resized.apply_sizing(zone_data, level="zone")
        airflow.reconcile()
        resized.changes.extend(airflow.changes)
        resized.skipped.extend(airflow.skipped)
        plant_data = first.sizing
        if resized.changes:
            # The plant design flow depends on the newly allocated terminal loads.
            second = sizing_idf.run(weather, ep_dir=ep_dir, verbose=False, as_dataframe=False)
            if valid(second):
                plant_data = second.sizing
            else:
                warnings.warn('Zone Autosize capacity sharing skipped: revised sizing failed.')
                self.skipped.append(('zone','all','revised sizing failed'))
                sizing_idf = self.to_sizing_idf()
                resized = EnergyPlusAutosizer(sizing_idf)
        resized.apply_sizing(plant_data, level='plant')
        for group in self.refrigerant_groups:
            group.apply_capacity_sizing(sizing_idf, plant_data, resized.changes, resized.skipped)
        self.sizing_data = plant_data
        self.changes = resized.changes
        self.skipped.extend(resized.skipped)
        for field in ('Run Simulation for Sizing Periods', 'Run Simulation for Weather File Run Periods'):
            sizing_idf['SimulationControl'][0][field] = self.idf['SimulationControl'][0][field]
        if resized.skipped:
            warnings.warn(f'Autosize capacity sharing skipped for {resized.skipped!r}')
        return sizing_idf if resized.changes else self.idf

    def apply_sizing(self, data, level=None):
        self.zone_shares = self._source_shares(data) if level != "plant" else {}
        for group in self.groups:
            if level is not None and group.level != level:
                continue
            if group.level == 'plant':
                self._apply_plant(group, data)
            else:
                self._apply_zone(group, data)
        return self.changes



# ---------------------------------------------------------------------------- #
#                           HVAC EQUIPMENT ROTATION                            #
# ---------------------------------------------------------------------------- #

class EnergyPlusRotation:

    RECOVERY_TOLERANCE = 0.1  # K; restore capacity before 0.5 K occupied unmet criterion

    def __init__(self, idf:IDF, sizing:dict|None=None) -> None:
        self.idf = idf
        self.sizing = sizing
        self.changes = []
        self.skipped = []

    def _size(self, kind:str, name:str, description:str, unit:str='W'):
        return _component_size(self.sizing, kind, name, description, unit, ("user-specified ", "design size ", ""))

    @staticmethod
    def _daily_ranks(names:tuple[str,...]) -> list[tuple[str,...]]:
        order=tuple(sorted(names))
        n=len(order)
        days=366 if calendar.isleap(Setting.DEFAULT_YEAR) else 365
        ranks=[]
        for day in range(days):
            # Avoid fixing the lead to a weekday when n is a multiple of seven.
            shift=day//n if n%7==0 else 0
            first=(day+shift)%n
            ranks.append(order[first:]+order[:first])
        return ranks

    @staticmethod
    def _daily_schedule(name:str, values:list[int], schedule_type:str) -> list:
        fields = [name, schedule_type]
        start = date(Setting.DEFAULT_YEAR, 1, 1)
        for i, value in enumerate(values):
            if i < len(values)-1 and values[i+1] == value:
                continue
            day = start + timedelta(days=i)
            fields.extend([f'Through: {day.month}/{day.day}', 'For: AllDays', 'Until: 24:00', value])
        return fields

    def _plant_groups(self):
        for plant in self.idf["PlantLoop"]:
            scheme = _find_idf_object(self.idf, "PlantEquipmentOperationSchemes", plant["Plant Equipment Operation Scheme Name"])
            if scheme is None or _field(scheme, "Control Scheme 2 Object Type") is not None:
                continue
            if str(_field(scheme, "Control Scheme 1 Schedule Name")).casefold() != "allon":
                continue
            kind = _field(scheme, "Control Scheme 1 Object Type")
            operation = _find_idf_object(self.idf, kind, _field(scheme, "Control Scheme 1 Name"))
            if operation is None:
                continue
            if kind in ("PlantEquipmentOperation:HeatingLoad", "PlantEquipmentOperation:CoolingLoad"):
                if plant["Load Distribution Scheme"] not in ("UniformLoad", "UniformPLR", "SequentialLoad"):
                    continue
                if _field(operation, "Range 2 Equipment List Name") is not None:
                    continue
                equipment = _find_idf_object(self.idf, "PlantEquipmentList", _field(operation, "Range 1 Equipment List Name"))
                if equipment is None:
                    continue
                members = [(t,_field(equipment,f"Equipment {i} Name"))
                           for i,t in _numbered(equipment,"Equipment {} Object Type")]
                if len(members) < 2:
                    continue
                # A storage heat exchanger is an available chilled-water supply
                # path, not a second compressor. Its native capacity and storage
                # control remain independent of the producer schedule.
                if any(t not in PLANT_CAPACITY and not (
                    t == "HeatExchanger:FluidToFluid" and n.endswith(" DirectCoolingHeatExchanger")
                ) for t,n in members):
                    continue
            else:
                continue
            if all(_find_idf_object(self.idf,t,n) is not None for t,n in members):
                yield plant, scheme, kind, operation, members

    @staticmethod
    def _identities(members:list[tuple[str,str]]) -> dict[str,tuple[str,str]]:
        """Stable resource identity; generated list indices do not determine rank."""
        grouped = {}
        for kind, name in members:
            grouped.setdefault((kind, re.sub(r'_\d+$', '', name)), []).append((kind, name))
        return {f'{kind}|{name}|{i}': member
                for (kind,name), group in sorted(grouped.items())
                for i,member in enumerate(sorted(group), 1)}

    def _plant_capacity(self, kind:str, name:str) -> float|None:
        obj = _find_idf_object(self.idf, kind, name)
        field, desc = PLANT_CAPACITY[kind]
        value = _field(obj, field)
        if not _positive(value):
            value = self._size(kind, name, desc)
        if not _positive(value):
            return None
        maximum = _field(obj, 'Maximum Part Load Ratio', 1)
        return float(value) * (float(maximum) if _positive(maximum) else 1.)

    def _apply_plant(self) -> None:
        for plant, scheme, kind, operation, members in self._plant_groups():
            name = plant["Name"]
            identities = self._identities(members)
            # EP 26.2: only 8 native operation schemes. Grouping contiguous
            # ranks extends a daily cycle to every source without extra ranges.
            # https://github.com/NatLabRockies/EnergyPlus/blob/v26.2.0/idd/Energy%2B.idd.in
            keys = tuple(sorted(identities))
            n, group_count = len(keys), min(len(keys), 8)
            buckets = [keys[n*i//group_count:n*(i+1)//group_count] for i in range(group_count)]
            leaders = [rank[0] for rank in self._daily_ranks(keys)]
            daily = [next(i for i,g in enumerate(buckets) if leader in g) for leader in leaders]
            disabled = [set(buckets[i][:buckets[i].index(lead)]) for i,lead in zip(daily,leaders)]
            # Only individual source branches may be disabled. A storage/HX
            # branch is never shut off by this production rotation controller.
            branchlist = _find_idf_object(self.idf,"BranchList",plant["Plant Side Branch List Name"])
            branches = {}
            for _, branchname in _numbered(branchlist,"Branch {} Name"):
                branch = _find_idf_object(self.idf,"Branch",branchname)
                comps = [(typ,_field(branch,f"Component {i} Name"))
                         for i,typ in _numbered(branch,"Component {} Object Type")]
                if len(comps)==1 and comps[0][0] in PLANT_CAPACITY:
                    branches[comps[0]]=branchname
            plant["Load Distribution Scheme"]="SequentialLoad"
            for i,bucket in enumerate(buckets,1):
                suffix=f" Lead rotation {i}"
                groups=buckets[i-1:]+buckets[:i-1]
                rank=tuple(k for group in groups for k in group)
                schedule=scheme["Name"]+suffix
                self.idf["Schedule:Compact"].append(self._daily_schedule(
                    schedule,[int(day==i-1) for day in daily],"ScheduleTypeLimits:Onoff"))
                opname=operation["Name"]+suffix
                eqname=opname+" EquipmentList"
                fields={"Name":eqname}
                for j,key in enumerate(rank,1):
                    et,en=identities[key]
                    fields.update({f"Equipment {j} Object Type":et,f"Equipment {j} Name":en})
                self.idf["PlantEquipmentList"].append(fields)
                self.idf[kind].append({"Name":opname,"Load Range 1 Lower Limit":0,
                                       "Load Range 1 Upper Limit":1e20,"Range 1 Equipment List Name":eqname})
                scheme.update({f"Control Scheme {i} Object Type":kind,
                               f"Control Scheme {i} Name":opname,
                               f"Control Scheme {i} Schedule Name":schedule})
            p="GenPL"+hashlib.sha256(name.encode()).hexdigest()[:10]
            lines=[]
            # EP 26.2 EMS branch supervisory control. For large groups only,
            # disable the preceding branches until the remaining capacity or
            # actual unassigned load requires them; never gate storage branches.
            # https://bigladdersoftware.com/epx/docs/26-2/ems-application-guide/ems-application-guide.html#plant-supervisory-control
            controls=[]
            releases=[]
            capacities={k:(self._plant_capacity(*identities[k]) or 0)
                        for k in keys if identities[k][0] in PLANT_CAPACITY}
            for i,key in enumerate(keys):
                mask=[int(key in d) for d in disabled]
                if not any(mask) or identities[key] not in branches:continue
                sch=p+"Mask"+str(i)
                self.idf["Schedule:Compact"].append(self._daily_schedule(sch,mask,"ScheduleTypeLimits:Onoff"))
                self.idf["EnergyManagementSystem:Sensor"].append([p+"M"+str(i),sch,"Schedule Value"])
                self.idf["EnergyManagementSystem:Actuator"].append([p+"A"+str(i),branches[identities[key]],"Supply Side Branch","On/Off Supervisory"])
                controls.extend([f"IF {p}M{i} > 0",f"SET {p}A{i} = 0","ELSE",f"SET {p}A{i} = Null","ENDIF"])
                releases.append(f"SET {p}A{i} = Null")
            if controls:
                mode="Heating" if kind.endswith("HeatingLoad") else "Cooling"
                self.idf["EnergyManagementSystem:Sensor"].append([p+"Load",name,f"Plant Supply Side {mode} Demand Rate"])
                self.idf["EnergyManagementSystem:Sensor"].append([p+"ND",name,"Plant Supply Side Not Distributed Demand Rate"])
                threshold=p+"Threshold"
                values=[sum(capacities.get(key,0) for key in keys if key not in d) for d in disabled]
                self.idf["Schedule:Compact"].append(self._daily_schedule(threshold,values,"ScheduleTypeLimits:Real"))
                self.idf["EnergyManagementSystem:Sensor"].append([p+"Threshold",threshold,"Schedule Value"])
                lines += [f"IF ((@Abs {p}Load) < {p}Threshold) && ((@Abs {p}ND) < 1)",
                          *controls,"ELSE",*releases,"ENDIF"]
            if lines:
                self.idf["EnergyManagementSystem:Program"].append([p+"Control",*lines])
                self.idf["EnergyManagementSystem:ProgramCallingManager"].append([p+"Manager","InsideHVACSystemIterationLoop",p+"Control"])
            self.changes.append(("plant",name,"daily sequential dispatch; storage operation retained"))

    def _zone_capacity(self, kind:str, name:str, mode:str) -> tuple[float|None,str,str]|None:
        obj = _find_idf_object(self.idf, kind,name)
        if obj is None:
            return None
        field = _field
        size = self._size
        positive = _positive
        if kind.startswith('ZoneHVAC:Baseboard:'):
            if mode == 'Cooling':
                return None
            capacity = field(obj, 'Heating Design Capacity')
            if not positive(capacity):
                capacity = size(kind,name,'Heating Design Capacity')
            if not positive(capacity):
                capacity = size(kind,name,'Heating Load')
            if kind == 'ZoneHVAC:Baseboard:RadiantConvective:Steam' and not positive(capacity):
                # E+ 26.2 sizing capacity is not printed (PrintFlag=false):
                # https://github.com/NREL/EnergyPlus/blob/v26.2.0/src/EnergyPlus/SteamBaseboardRadiator.cc
                # Reconstruct from rated steam flow and saturated steam at 100 C.
                flow = size(kind,name,'Maximum Steam Flow Rate','m3/s')
                subcool = field(obj,'Degree of SubCooling',0)
                if positive(flow):
                    capacity = flow*0.59817*(2256500+subcool*4216)
            return capacity,'baseboard',field(obj,'Availability Schedule Name','ALLON')
        if kind.startswith('ZoneHVAC:LowTemperatureRadiant:'):
            if mode != 'Heating':
                return None  # EPlusSimple's radiant floor is heating-only.
            capacity = field(obj,mode+' Design Capacity')
            if not positive(capacity):
                capacity = size(kind,name,mode+' Design Capacity')
            if not positive(capacity):
                capacity = size(kind,name,mode+' Capacity')
            return capacity,'radiant',field(obj,'Availability Schedule Name','ALLON')
        if kind not in ('ZoneHVAC:TerminalUnit:VariableRefrigerantFlow','ZoneHVAC:FourPipeFanCoil'):
            return None
        coil_kind = field(obj,mode+' Coil Object Type')
        coil_name = field(obj,mode+(' Coil Object Name' if kind.endswith('VariableRefrigerantFlow') else ' Coil Name'))
        coil = _find_idf_object(self.idf, coil_kind,coil_name)
        if coil is None:
            return None
        if kind.endswith('VariableRefrigerantFlow'):
            rated = 'Gross Rated Heating Capacity' if mode == 'Heating' else 'Gross Rated Total Cooling Capacity'
            capacity = field(coil,rated)
            if not positive(capacity):
                capacity = size(coil_kind,coil_name,rated)
            if mode == 'Cooling' and positive(capacity):
                shr = field(coil,'Gross Rated Sensible Heat Ratio')
                if not positive(shr):
                    shr = size(coil_kind,coil_name,'Gross Rated Sensible Heat Ratio','')
                capacity = capacity*shr if positive(shr) else None
            category = 'AHU' if 'AirHandlingUnit' in name else 'DX'
            availability = field(coil,'Availability Schedule Name',field(obj,'Terminal Unit Availability Schedule','ALLON'))
        else:
            if mode == 'Heating':
                capacity = size(coil_kind,coil_name,'Rated Capacity')
                if not positive(capacity):
                    capacity = field(coil,'Rated Capacity')
            else:
                # Sensible design capacity, not the gross cooling load.
                def design(key,unit):
                    value = field(coil,key)
                    return value if isinstance(value,(int,float)) else size(coil_kind,coil_name,key,unit)
                flow = design('Design Air Flow Rate','m3/s')
                inlet = design('Design Inlet Air Temperature','C')
                outlet = design('Design Outlet Air Temperature','C')
                capacity = 1.2*1006*flow*(inlet-outlet) if positive(flow) and isinstance(inlet,(int,float)) and isinstance(outlet,(int,float)) else None
            category = 'AHU' if 'AirHandlingUnit' in name else 'FCU'
            availability = field(coil,'Availability Schedule Name',field(obj,'Availability Schedule Name','ALLON'))
        return capacity,category,availability

    def _vrf_groups(self) -> dict[str,str]:
        groups = {}
        for obj in self.idf['ZoneTerminalUnitList']:
            group = _field(obj,'Zone Terminal Unit List Name')
            i = 1
            while name := _field(obj,f'Zone Terminal Unit Name {i}'):
                groups[str(name).casefold()] = str(group).casefold()
                i += 1
        return groups

    def _zone_groups(self):
        vrf_groups = self._vrf_groups()
        for equipment in self.idf['ZoneHVAC:EquipmentList']:
            if _field(equipment,'Load Distribution Scheme','SequentialLoad') != 'SequentialLoad':
                continue
            zone = next((obj['Zone Name'] for obj in self.idf['ZoneHVAC:EquipmentConnections']
                         if obj['Zone Conditioning Equipment List Name'] == equipment['Name']),None)
            if zone is None:
                continue
            for mode in ('Heating','Cooling'):
                entries, mandatory, inactive, unsupported, vrf = [], [], [], [], []
                field = 'Heating or No-Load Sequence' if mode == 'Heating' else 'Cooling Sequence'
                i = 1
                while kind := _field(equipment,f'Zone Equipment {i} Object Type'):
                    name = _field(equipment,f'Zone Equipment {i} Name')
                    seq = _field(equipment,f'Zone Equipment {i} {field}',0)
                    fraction = _field(equipment,f'Zone Equipment {i} Sequential {mode} Fraction Schedule Name')
                    if seq:
                        if kind in ('ZoneHVAC:AirDistributionUnit','ZoneHVAC:EnergyRecoveryVentilator'):
                            mandatory.append((seq,i))
                        elif str(fraction).casefold() == 'alloff':
                            inactive.append(i)
                        else:
                            cap = self._zone_capacity(kind,name,mode)
                            if cap is None:
                                unsupported.append(name)
                            else:
                                entries.append((seq,i,kind,name,*cap))
                            group = vrf_groups.get(str(name).casefold())
                            if group is not None:
                                vrf.append(group)
                    i += 1
                if len(entries)+len(unsupported) < 2:
                    continue
                # Indoor terminals on the same VRF outdoor unit are not
                # independent capacities. Preserve existing mode distribution.
                # This also avoids disturbing its shared low-load cycling.
                if len(vrf) != len(set(vrf)):
                    self.skipped.append(('zone',zone,mode,'same outdoor VRF group; keep existing distribution'))
                    continue
                if unsupported:
                    self.skipped.append(('zone',zone,mode,'unsupported terminal',tuple(unsupported)))
                    continue
                # Non-load-following radiant equipment and outdoor-air terminals
                # precede other equipment in physical simulation order.
                entries.sort(key=lambda e:(0 if e[-2]=='radiant' else 1 if e[-2]=='AHU' else 2,e[3].casefold()))
                yield equipment, zone, mode, entries, mandatory, inactive

    def prepare(self, weather:str, *, ep_dir:str|None=None) -> IDF:
        """Prepare a private IDF; reuse the sizing result from Q1 when available."""
        if not len(self.idf['SimulationControl']) or _field(self.idf['SimulationControl'][0],
            'Run Simulation for Weather File Run Periods','No') != 'Yes':
            return self.idf
        plant_groups = list(self._plant_groups())
        zone_groups = list(self._zone_groups())
        if not plant_groups and not zone_groups:
            return self.idf
        unresolved = any(len(members)>8 and any(t in PLANT_CAPACITY and not _positive(self._plant_capacity(t,n))
                         for t,n in members) for *_,members in plant_groups)
        unresolved |= any(not _positive(m[4]) for _,_,_,members,_,_ in zone_groups for m in members)
        if self.sizing is None and unresolved:
            sizing_idf = EnergyPlusAutosizer(self.idf).to_sizing_idf()
            result = sizing_idf.run(weather, ep_dir=ep_dir, verbose=False, as_dataframe=False)
            if result.sizing is not None and result.err is not None and not any(row['type'] in ('Severe', 'Fatal') for row in result.err):
                self.sizing = result.sizing
            else:
                warnings.warn('Rotation sizing unavailable; unresolved groups retain their existing control.')
        copy = EnergyPlusRotation(_copy_idf(self.idf), self.sizing)
        copy.apply()
        self.changes = copy.changes
        self.skipped = copy.skipped
        return copy.idf if self.changes else self.idf

    def apply(self) -> None:
        """Apply to an independent IDF with the available sizing information."""
        self._apply_plant()
        self._apply_zone()

    def _apply_zone(self) -> None:
        # E+ 26.2: https://github.com/NREL/EnergyPlus/blob/v26.2.0/src/EnergyPlus/ZoneEquipmentManager.cc
        # SequentialLoad uses actual residual load in static simulation order.
        # The daily priority specifies the planned output, not execution order.
        for eq, zone, mode, entries, mandatory, inactive in self._zone_groups():
            if not all(_positive(x[4]) for x in entries):
                self.skipped.append(('zone', zone, mode, 'nominal sensible capacity unavailable'))
                continue
            order = [i for _,i in sorted(mandatory)] + [e[1] for e in entries] + inactive
            seqfield = 'Heating or No-Load Sequence' if mode == 'Heating' else 'Cooling Sequence'
            for n,j in enumerate(order,1):
                eq[f'Zone Equipment {j} {seqfield}'] = n
            N = len(entries)
            identity = tuple((x[3] for x in entries))
            daily_rank = self._daily_ranks(identity)
            p = 'GenZR' + hashlib.sha256((zone + mode).encode()).hexdigest()[:10]
            for j, name in enumerate(identity):
                rankname = p + 'Rank' + str(j)
                compact = self._daily_schedule(rankname, [r.index(name) + 1 for r in daily_rank], 'ScheduleTypeLimits:Real')
                self.idf['Schedule:Compact'].append(compact)
                self.idf['EnergyManagementSystem:Sensor'].append([p + 'R' + str(j), rankname, 'Schedule Value'])
            self.idf['EnergyManagementSystem:Sensor'].append([p + 'L', zone, 'Zone Predicted Sensible Load to ' + mode + ' Setpoint Heat Transfer Rate'])
            self.idf['EnergyManagementSystem:Sensor'].append([p + 'T', zone, 'Zone Air Temperature'])
            self.idf['EnergyManagementSystem:Sensor'].append([p + 'SP', zone, 'Zone Thermostat ' + mode + ' Setpoint Temperature'])
            lines = [f'SET {p}Q = ' + (p + 'L' if mode == 'Heating' else '-' + p + 'L')]
            for i, (seq, j, typ, name, c, category, avail) in enumerate(entries):
                f = p + 'Frac' + str(i)
                self.idf['Schedule:Constant'].append([f, 'ScheduleTypeLimits:Fraction', 1])
                eq[f'Zone Equipment {j} Sequential {mode} Fraction Schedule Name'] = f
                self.idf['EnergyManagementSystem:Actuator'].append([p + 'A' + str(i), f, 'Schedule:Constant', 'Schedule Value'])
                self.idf['EnergyManagementSystem:Sensor'].append([p + 'V' + str(i), avail, 'Schedule Value'])
                lines += [
                    f'SET {p}C{i} = 0',
                    f'IF {p}V{i} > 0',
                    f'SET {p}C{i} = {c}',
                    'ENDIF',
                    f'SET {p}S{i} = 0',
                    f'SET {p}A{i} = 0',
                ]
                if category == 'radiant':
                    # https://github.com/NREL/EnergyPlus/blob/v26.2.0/src/EnergyPlus/LowTempRadiantSystem.cc
                    # The floor controls its own temperature;
                    # gate its availability, retaining the underlying surface heat balance.
                    av = p + 'Radiant' + str(i)
                    self.idf['Schedule:Constant'].append([av, 'ScheduleTypeLimits:Fraction', 1])
                    self.idf[typ][name]['Availability Schedule Name'] = av
                    self.idf['EnergyManagementSystem:Actuator'].append([p + 'Rad' + str(i), av, 'Schedule:Constant', 'Schedule Value'])
                    lines.append(f'SET {p}Rad{i} = 0')
            # Fill nominal capacity in daily order until the predicted load
            # is covered. No minimum-count or capacity-ranked subset search.
            lines += [
                f'IF {p}Q > 1',
                f'SET {p}Unallocated = {p}Q',
                f'SET {p}Pos = 1',
                f'WHILE ({p}Pos <= {N}) && ({p}Unallocated > 0)',
            ]
            for j in range(N):
                lines += [
                    f'IF {p}R{j} == {p}Pos',
                    f'SET {p}S{j} = @Min {p}C{j} {p}Unallocated',
                    f'SET {p}Unallocated = {p}Unallocated - {p}S{j}',
                    'ENDIF',
                ]
            lines += [f'SET {p}Pos = {p}Pos + 1', 'ENDWHILE']
            # If the preceding room state is outside the tolerance, release
            # all available equipment for comfort recovery.
            expr = f'{p}SP - {p}T' if mode == 'Heating' else f'{p}T - {p}SP'
            lines += [f'IF ({expr}) > {self.RECOVERY_TOLERANCE}']
            for i in range(N):
                lines.append(f'SET {p}S{i} = {p}C{i}')
            lines += ['ENDIF']
            lines += [f'SET {p}Remain = 0']
            for i in range(N):
                lines.append(f'SET {p}Remain = {p}Remain + {p}S{i}')
            for i in range(N):
                lines += [
                    f'IF {p}Remain > 0',
                    f'SET {p}A{i} = {p}S{i} / {p}Remain',
                    'ENDIF',
                    f'SET {p}Remain = {p}Remain - {p}S{i}',
                ]
                if entries[i][-2] == 'radiant':
                    lines += [f'IF {p}S{i} > 0', f'SET {p}Rad{i} = {p}V{i}', 'ENDIF']
            # Last controllable terminal receives actual remaining load.
            for i in reversed(range(N)):
                if entries[i][-2] == 'radiant':
                    continue
                lines += [f'IF {p}C{i} > 0']
                lines += [f'SET {p}A{i} = 1']
                for j in reversed(range(i)):
                    if entries[j][-2] != 'radiant':
                        lines += [f'ELSEIF {p}C{j} > 0', f'SET {p}A{j} = 1']
                lines += ['ENDIF']
                break
            lines += ['ENDIF']
            self.idf['EnergyManagementSystem:Program'].append([p + 'Control', *lines])
            self.idf['EnergyManagementSystem:ProgramCallingManager'].append([
                p + 'Manager', 'AfterPredictorBeforeHVACManagers', p + 'Control'
            ])
            self.changes.append(('zone', zone, mode, 'daily sequential priority; actual residual; comfort recovery'))

class DomesticHotWaterDispatch:
    """Distribute the mixed DHW draw using predicted remaining plant capacity.

    Design sizing is performed with the original fixture shares. The annual
    simulation uses frozen heat-source ratings and an independent flow reserve.
    """

    def __init__(self, idf:IDF, sources:list[HotWaterSourceGroup], zones:list[Zone],
                 sizing:dict|None) -> None:
        self.idf = idf
        self.sources = sources
        self.zones = zones
        self.sizing = sizing
        self.skipped = []
        self.changes = []

    def run(self) -> None:
        if len(self.sources) < 2:
            return
        systems = [
            DomesticHotWater(f"DHW_{i}", source, len(source.systems) / sum(len(s.systems) for s in self.sources))
            for i, source in enumerate(self.sources, 1)
        ]
        fixtures = [(system, zone, _find_idf_object(self.idf, "WaterUse:Equipment", system.idf_get_objname(zone)))
                    for system in systems for zone in self.zones]
        fixtures = [(system, zone, obj) for system, zone, obj in fixtures if obj is not None]
        if not fixtures:
            return
        # Build all changes before applying them. Unresolved capacities retain
        # the current native static allocation, not a guessed zero capacity.
        objects, updates, lines, sensors = [], [], [], {}
        rotation = EnergyPlusRotation(self.idf, self.sizing)
        solar = any(source.collectors for source in self.sources)
        source_by_component = {}
        for i, source in enumerate(self.sources, 1):
            q = 0
            for j, unit in enumerate(source.systems):
                if isinstance(unit, SolarThermalCollector):
                    continue
                kind, name = unit.idf_get_objtypename(source), unit.idf_get_objname(source, j)
                obj = _find_idf_object(self.idf, kind, name)
                if obj is None or kind not in PLANT_CAPACITY:
                    self.skipped.append((source.name, "unresolved heat source", name))
                    return
                field, desc = PLANT_CAPACITY[kind]
                value = _field(obj, field)
                if not _positive(value):
                    value = rotation._size(kind, name, desc)
                    if not _positive(value):
                        self.skipped.append((source.name, "unresolved source design capacity", name))
                        return
                    updates.append((obj, field, value))
                limit = _field(obj, "Maximum Part Load Ratio", 1)
                q += value * (limit if _positive(limit) else 1)
            lines.append(f"SET DHWA{i} = {q}")
            # Existing owning-loop collector geometry and radiation sensor.
            prefix = "ST_" + source.name.encode().hex()
            if solar:
                lines.append(f"SET DHWFree{i} = 0")
                for j, (collector, count) in enumerate(Counter(source.collectors).items()):
                    lines.append(f"SET DHWFree{i} = DHWFree{i} + (@Max 0 {prefix}_I{j}) * {collector.area * count * collector.efficiency}")
                lines.append(f"SET DHWA{i} = DHWA{i} + DHWFree{i}")
            branchlist = self.idf["BranchList"][source.idf_demandbranchlistname]
            for _, branchname in _numbered(branchlist, "Branch {} Name"):
                branch = self.idf["Branch"][branchname]
                for j, kind in _numbered(branch, "Component {} Object Type"):
                    name = _field(branch, f"Component {j} Name")
                    if not kind.startswith(("Pipe:", "Pump:", "WaterUse:")):
                        source_by_component[(kind, name)] = i

        # Reuse existing EnergyPlusRotation capacity extraction. Each predicted
        # zone load is traversed ONCE in the existing sequential heating order,
        # including other heating terminals (which also consume predicted load).
        for k, connection in enumerate(self.idf["ZoneHVAC:EquipmentConnections"], 1):
            zone = _field(connection, "Zone Name")
            eq = _find_idf_object(self.idf, "ZoneHVAC:EquipmentList", _field(connection, "Zone Conditioning Equipment List Name"))
            if eq is None:
                continue
            terminals = []
            for j, kind in _numbered(eq, "Zone Equipment {} Object Type"):
                seq = _field(eq, f"Zone Equipment {j} Heating or No-Load Sequence", 0)
                name = _field(eq, f"Zone Equipment {j} Name")
                frac = _field(eq, f"Zone Equipment {j} Sequential Heating Fraction Schedule Name", "ALLON")
                if not seq or str(frac).casefold() == "alloff" or kind in ("ZoneHVAC:AirDistributionUnit", "ZoneHVAC:EnergyRecoveryVentilator", "ZoneHVAC:IdealLoadsAirSystem"):
                    continue
                obj = _find_idf_object(self.idf, kind, name)
                if obj is None:
                    continue
                linked = (kind, name)
                if kind == "ZoneHVAC:FourPipeFanCoil":
                    linked = (_field(obj, "Heating Coil Object Type"), _field(obj, "Heating Coil Name"))
                i = source_by_component.get(linked)
                cap = rotation._zone_capacity(kind, name, "Heating")
                if i is not None and cap is None:
                    self.skipped.append((zone, "unresolved shared heating terminal", name))
                    return
                if cap is not None:
                    terminals.append((seq, i, cap, frac, name))
            if not any(i is not None for _, i, _, _, _ in terminals):
                continue
            if any(not _positive(cap[0]) for _, _, cap, _, _ in terminals):
                self.skipped.append((zone, "unresolved heating terminal design capacity"))
                return
            sensor = f"DHWZ{k}"
            objects.append(IdfObject("EnergyManagementSystem:Sensor", [sensor, zone, "Zone Predicted Sensible Load to Heating Setpoint Heat Transfer Rate"]))
            lines.append(f"SET DHWR = @Max 0 {sensor}")
            for _, i, (cap, _, avail), frac, _ in sorted(terminals, key=lambda x:x[0]):
                for schedule in (avail, frac):
                    if schedule not in sensors:
                        sensor = f"DHWS{len(sensors)+1}"
                        sensors[schedule] = sensor
                        objects.append(IdfObject("EnergyManagementSystem:Sensor", [sensor, schedule, "Schedule Value"]))
                lines += [
                    "SET DHWH = 0",
                    f"IF {sensors[avail]} > 0",
                    f"SET DHWH = @Min {cap} (DHWR * (@Min 1 (@Max 0 {sensors[frac]})))",
                    "ENDIF", "SET DHWR = @Max 0 (DHWR - DHWH)",
                ]
                if i is not None:
                    lines.append(f"SET DHWA{i} = DHWA{i} - DHWH")
                    if solar:
                        lines.append(f"SET DHWFree{i} = @Max 0 (DHWFree{i} - DHWH)")

        for i in range(1, len(systems)+1):
            lines.append(f"SET DHWA{i} = @Max 0 DHWA{i}")
        lines.append("SET DHWTotal = " + " + ".join(f"DHWA{i}" for i in range(1,len(systems)+1)))
        full = DomesticHotWater("DHW")
        if solar:
            # Only the existing passive source gets priority, after its own
            # predicted space-heating load. No heat transfer across loops.
            flows = {}
            for system, zone, obj in fixtures:
                if system is systems[0]:
                    profile = _field(obj, "Flow Rate Fraction Schedule Name")
                    flows[profile] = flows.get(profile, 0) + full.idf_get_peak_flow_rate(zone)
            for profile in flows:
                if profile not in sensors:
                    sensor = f"DHWS{len(sensors)+1}"
                    sensors[profile] = sensor
                    objects.append(IdfObject("EnergyManagementSystem:Sensor", [sensor, profile, "Schedule Value"]))
            cold = DomesticHotWater.COLDWATER_TEMPERATURE_SCHEDULE_NAME
            objects.append(IdfObject("EnergyManagementSystem:Sensor", ["DHWColdDispatch",
                cold if cold in self.idf["Schedule:Constant"].names else "Environment",
                "Schedule Value" if cold in self.idf["Schedule:Constant"].names else "Site Mains Water Temperature"]))
            lines.append("SET DHWNeed = 0")
            for profile, flow in flows.items():
                lines.append(f"SET DHWNeed = DHWNeed + ({sensors[profile]} * {flow * 999.898 * 4180}) * (@Max 0 ({DomesticHotWater.TARGET_TEMPERATURE} - DHWColdDispatch))")
            for i, system in enumerate(systems, 1):
                lines.append(f"SET DHWFree{i} = @Min DHWA{i} DHWFree{i}")
                if system.source.collectors and all(isinstance(unit, SolarThermalCollector) for unit in system.source.systems):
                    dt = f"(@Max 0 ({DomesticHotWater.TARGET_TEMPERATURE} - DHWColdDispatch))"
                    lines.append(f"SET DHWFree{i} = DHWFree{i} * {dt} / ({dt} + 0.5)")
            lines += [
                "SET DHWFreeTotal = " + " + ".join(f"DHWFree{i}" for i in range(1,len(systems)+1)),
                "SET DHWPaidTotal = @Max 0 (DHWTotal - DHWFreeTotal)",
                "SET DHWFreeUsed = @Min DHWNeed DHWFreeTotal",
            ]
        # Distinct schedules can be shared across zones; schedule value stays
        # native 0..1 and each fixture preserves its original mixed-water draw.
        schedule_actuators = {}
        for i, system in enumerate(systems, 1):
            lines += [f"SET DHWF{i} = {system.fraction}", "IF DHWTotal > 0",
                      f"SET DHWF{i} = DHWA{i} / DHWTotal", "ENDIF"]
            if solar:
                lines += ["IF (DHWNeed > 0) && (DHWFreeTotal > 0)",
                          f"SET DHWAssigned = DHWFreeUsed * DHWFree{i} / DHWFreeTotal",
                          "IF DHWPaidTotal > 0",
                          f"SET DHWAssigned = DHWAssigned + (DHWNeed - DHWFreeUsed) * (DHWA{i} - DHWFree{i}) / DHWPaidTotal",
                          "ELSE",
                          f"SET DHWAssigned = DHWAssigned + (DHWNeed - DHWFreeUsed) * DHWA{i} / DHWTotal",
                          "ENDIF", f"SET DHWF{i} = DHWAssigned / DHWNeed", "ENDIF"]
            zones = [zone for f, zone, obj in fixtures if f is system]
            totalflow = sum(full.idf_get_peak_flow_rate(zone) for zone in zones)
            source = system.source
            loop = self.idf["PlantLoop"][source.idf_loopname]
            # Existing shared loops remain Auto for hydraulic flow, now with
            # full fixture flow. Dedicated loops have an explicit design rate.
            value = _field(loop, "Maximum Loop Flow Rate")
            if _positive(value) and value < totalflow:
                updates.append((loop, "Maximum Loop Flow Rate", totalflow))
            pump_kind = "Pump:ConstantSpeed" if source.pump_type == "constant" else "Pump:VariableSpeed"
            pump_name = f"{'ConstantPump' if source.pump_type == 'constant' else 'VSDPump'}_for_{source.idf_objname}"
            pump = _find_idf_object(self.idf, pump_kind, pump_name)
            field = "Design Flow Rate" if source.pump_type == "constant" else "Design Maximum Flow Rate"
            if pump is not None and _positive(_field(pump, field)) and pump[field] < totalflow:
                updates.append((pump, field, totalflow))
            for f, zone, obj in fixtures:
                if f is not system:
                    continue
                profile = _field(obj, "Flow Rate Fraction Schedule Name")
                if profile not in sensors:
                    sensor = f"DHWS{len(sensors)+1}"
                    sensors[profile] = sensor
                    objects.append(IdfObject("EnergyManagementSystem:Sensor", [sensor, profile, "Schedule Value"]))
                key = (i, profile)
                if key not in schedule_actuators:
                    name = f"DHWD{len(schedule_actuators)+1}"
                    schedule_actuators[key] = name
                    objects += [
                        IdfObject("Schedule:Constant", [name, "ScheduleTypeLimits:Fraction", system.fraction]),
                        IdfObject("EnergyManagementSystem:Actuator", [name+"Act", name, "Schedule:Constant", "Schedule Value"]),
                    ]
                    lines.append(f"SET {name}Act = (@Min 1 (@Max 0 {sensors[profile]})) * DHWF{i}")
                updates += [
                    (obj, "Peak Flow Rate", full.idf_get_peak_flow_rate(zone)),
                    (obj, "Flow Rate Fraction Schedule Name", schedule_actuators[key]),
                ]
        objects += [
            IdfObject("EnergyManagementSystem:Program", ["DHWDispatch", *lines]),
            IdfObject("EnergyManagementSystem:ProgramCallingManager", ["DHWDispatchManager", "AfterPredictorBeforeHVACManagers", "DHWDispatch"]),
        ]
        for obj, field, value in updates:
            obj[field] = value
        self.idf.append(*objects)
        self.changes.append(("DHW", "predicted remaining source capacity", len(self.sources)))

# ---------------------------------------------------------------------------- #
#                             HVAC AIRFLOW SIZING                              #
# ---------------------------------------------------------------------------- #

class EnergyPlusAirflowSizer:

    # EnergyPlus 26.2, DataHVACGlobals.hh: regular DX rated airflow per unit
    # of total capacity [m3/s/W], not the wider operating-flow warning range.
    # https://github.com/NatLabRockies/EnergyPlus/blob/v26.2.0/src/EnergyPlus/DataHVACGlobals.hh#L349-L350
    MIN_RATED_FLOW_RATIO = 0.00004027
    MAX_RATED_FLOW_RATIO = 0.00006041
    MODES = ("Heating", "Cooling")
    VRF = "ZoneHVAC:TerminalUnit:VariableRefrigerantFlow"
    FCU = "ZoneHVAC:FourPipeFanCoil"

    def __init__(self, idf:IDF) -> None:

        self.idf = idf
        self.targets = []
        self.changes = []
        self.skipped = []
        self.applied = []

        for connection in idf["ZoneHVAC:EquipmentConnections"]:
            zone = connection["Zone Name"]
            equipment = _find_idf_object(self.idf, "ZoneHVAC:EquipmentList", connection["Zone Conditioning Equipment List Name"])
            if equipment is None:
                continue
            for idx, kind in _numbered(equipment, "Zone Equipment {} Object Type"):
                if kind not in (self.VRF, self.FCU):
                    continue
                terminal = _find_idf_object(self.idf, kind, equipment[f"Zone Equipment {idx} Name"])
                fan = _find_idf_object(self.idf, _field(terminal, "Supply Air Fan Object Type"), _field(terminal, "Supply Air Fan Object Name", _field(terminal, "Supply Air Fan Name")))
                subcategory = _field(fan, "End-Use Subcategory", "") if fan else ""
                if kind == self.FCU:
                    # Ordinary FCU already has native Autosize; only AHUs need
                    # linked outside-air and fan-speed reconciliation.
                    target = subcategory == "EPS_CIRCULATION" and _auto(terminal["Maximum Supply Air Flow Rate"])
                else:
                    target = subcategory in ("EPS_DX_INDOOR", "EPS_HEATING", "EPS_COOLING", "EPS_CIRCULATION") and all(
                        _auto(terminal[f"{mode} Supply Air Flow Rate"]) for mode in self.MODES
                    )
                if target:
                    self.targets.append((zone, terminal, fan))

        self.sources = defaultdict(list)
        for source in idf["AirConditioner:VariableRefrigerantFlow"]:
            terminal_list = _find_idf_object(self.idf, "ZoneTerminalUnitList", source["Zone Terminal Unit List Name"])
            if terminal_list is not None:
                for _, name in _numbered(terminal_list, "Zone Terminal Unit Name {}"):
                    self.sources[name].append(source)


    @staticmethod
    def _component_size(data:dict, obj:IdfObject, field:str, unit:str) -> float|None:

        return _component_size(
            data, obj.idd.name, _name(obj), field, unit,
            ("user-specified ", "user-specified (scaled by flow / capacity) ", "design size "),
        )

    @staticmethod
    def _wetbulb(temperature:float, humidity_ratio:float, pressure:float) -> float:
        # Thermodynamic wet bulb from dry bulb, humidity ratio and pressure.
        # ASHRAE Fundamentals (Psychrometrics); same two-phase energy balance
        # as EP Psychrometrics.cc, PsyTwbFnTdbWPb.
        # https://github.com/NatLabRockies/EnergyPlus/blob/v26.2.0/src/EnergyPlus/Psychrometrics.cc
        lower, upper = -100.0, temperature
        for _ in range(50):
            t = (lower + upper) / 2
            if t >= 0:
                saturation = 611.21 * math.exp((18.678 - t/234.5) * t/(257.14+t))
                a, b, c = 2501, 2.326, 4.186
            else:
                saturation = 611.15 * math.exp((23.036 - t/333.7) * t/(279.82+t))
                a, b, c = 2830, 0.24, 2.1
            w_sat = 0.621945*saturation/(pressure-saturation)
            w = ((a-b*t)*w_sat - 1.006*(temperature-t))/(a+1.86*temperature-c*t)
            if w < humidity_ratio:
                lower = t
            else:
                upper = t
        return (lower + upper) / 2

    def _heating_setpoint(self, zone:str) -> float:

        thermostat = next((obj for obj in self.idf["ZoneControl:Thermostat"] if obj["Zone or ZoneList Name"] == zone), None)
        if thermostat is None:
            return 21.11  # EP rated heating inlet temperature.
        setpoint = _find_idf_object(self.idf, thermostat["Control 1 Object Type"], thermostat["Control 1 Name"])
        schedule_name = _field(setpoint, "Heating Setpoint Temperature Schedule Name") if setpoint else None
        compact = _find_idf_object(self.idf, "Schedule:Compact", schedule_name)
        constant = _find_idf_object(self.idf, "Schedule:Constant", schedule_name)
        if constant:
            return float(constant["Hourly Value"])
        values = []
        if compact:
            for _, value in _numbered(compact, "Field {}"):
                try:
                    values.append(float(value))
                except (ValueError, TypeError):
                    continue
        return max(values, default=21.11)

    def _heating_capacity(self, zone:str, source:IdfObject, data:dict) -> float:

        load, _, outdoor, humidity = data["zone_details"][(zone.casefold(), "heating")]
        indoor = self._heating_setpoint(zone)
        if source["Heating Performance Curve Outdoor Temperature Type"] == "WetBulbTemperature":
            outdoor = self._wetbulb(outdoor, humidity, data["pressure"])
        boundary = _find_idf_object(self.idf, "Curve:Cubic", source["Heating Capacity Ratio Boundary Curve Name"])
        region = "High" if outdoor > _evaluate_rating_curve(boundary, indoor) else "Low"
        curve = _find_idf_object(self.idf, "Curve:Biquadratic", source[f"Heating Capacity Ratio Modifier Function of {region} Temperature Curve Name"])
        modifier = _evaluate_rating_curve(curve, indoor, outdoor)
        if not _positive(modifier):
            raise ValueError("Invalid VRF capacity modifier at the design condition.")
        return load / modifier

    def _outdoor_flow(self, terminal:IdfObject) -> float:

        if terminal.idd.name == self.FCU:
            return float(terminal["Maximum Outdoor Air Flow Rate"])
        name = _name(terminal).casefold()
        return sum(
            obj["Maximum Outdoor Air Flow Rate"]
            for obj in self.idf["Controller:OutdoorAir"]
            if name in _name(obj).casefold()
        )

    def _coils(self, terminal:IdfObject) -> list[tuple]:

        return [
            (mode, coil, "Gross Rated Heating Capacity" if mode == "Heating" else "Gross Rated Total Cooling Capacity")
            for mode in self.MODES
            for coil in [_find_idf_object(self.idf, _field(terminal, f"{mode} Coil Object Type"), _field(terminal, f"{mode} Coil Object Name"))]
            if coil is not None
        ]

    def _set_flow(self, terminal:IdfObject, fan:IdfObject, flow:float, outdoor:float) -> None:

        if terminal.idd.name == self.FCU:
            terminal["Maximum Supply Air Flow Rate"] = flow
            terminal["Low Speed Supply Air Flow Ratio"] = max(0.5, outdoor/flow)
            terminal["Medium Speed Supply Air Flow Ratio"] = max(0.66, outdoor/flow)
        else:
            for mode in self.MODES:
                terminal[f"{mode} Supply Air Flow Rate"] = flow
                # Recirculating DX indoor units cycle off; AHUs ventilate even
                # when no conditioning load remains.
                if fan["End-Use Subcategory"] == "EPS_CIRCULATION":
                    terminal[f"No {mode} Supply Air Flow Rate"] = (
                        max(0.5*flow, outdoor) if fan.idd.name == "Fan:SystemModel" else flow
                    )
        if fan.idd.name == "Fan:SystemModel":
            fan["Design Maximum Air Flow Rate"] = flow
            low = max(0.5, outdoor/flow)
            for idx, ratio in enumerate((low, (low+1)/2, 1.0), 1):
                fan[f"Speed {idx} Flow Fraction"] = ratio
                fan[f"Speed {idx} Electric Power Fraction"] = ratio**3
        else:
            fan["Maximum Flow Rate"] = flow

    def _set_vrf(self, terminal:IdfObject, fan:IdfObject, capacity:float, flow:float, outdoor:float) -> tuple[float, float]:

        # Keep the existing mixed-air assumption (minimum 50% recirculation).
        # Do not impose an extra nominal airflow-per-watt target.
        flow = max(flow, 2*outdoor, self.MIN_RATED_FLOW_RATIO*capacity)
        capacity = max(capacity, flow/self.MAX_RATED_FLOW_RATIO)
        self._set_flow(terminal, fan, flow, outdoor)
        for _, coil, field in self._coils(terminal):
            coil[field] = capacity
            coil["Rated Air Flow Rate"] = flow
        terminal["Rated Heating Capacity Sizing Ratio"] = None
        for source in self.sources[_name(terminal)]:
            if _auto(source["Gross Rated Heating Capacity"]):
                source["Rated Heating Capacity Sizing Ratio"] = None
        return capacity, flow

    def apply(self, original:dict) -> dict:

        data = deepcopy(original)
        for zone, terminal, fan in self.targets:
            outdoor = self._outdoor_flow(terminal)
            name = _name(terminal)
            if terminal.idd.name == self.FCU:
                flow = self._component_size(data, terminal, "Maximum Supply Air Flow Rate", "m3/s")
                if not _positive(flow):
                    self.skipped.append((zone, "Supply", "missing AHU design airflow: "+name))
                    continue
                flow = max(flow, 2*outdoor)
                self._set_flow(terminal, fan, flow, outdoor)
            else:
                coils = self._coils(terminal)
                if not coils or any(not _auto(coil[field]) for _, coil, field in coils):
                    self.skipped.append((zone, "Supply", "no active Auto DX coil or explicit coil rating: "+name))
                    continue
                details = [data["zone_details"].get((zone.casefold(), mode.casefold())) for mode, _, _ in coils]
                capacities = [self._component_size(data, coil, field, "W") for _, coil, field in coils]
                if any(detail is None for detail in details) or any(not _positive(c) for c in capacities):
                    self.skipped.append((zone, "Supply", "missing DX design airflow/capacity: "+name))
                    continue
                if any(mode == "Heating" for mode, _, _ in coils):
                    try:
                        if not self.sources[name]:
                            raise ValueError("Missing VRF outdoor-unit connection.")
                        capacities.extend(self._heating_capacity(zone, source, data) for source in self.sources[name])
                    except (TypeError, ValueError, KeyError, AttributeError):
                        self.skipped.append((zone, "Heating", "missing DX design condition or capacity curve: "+name))
                        continue
                capacity, flow = self._set_vrf(terminal, fan, max(capacities), max(d[1] for d in details), outdoor)
                # Q1 reads the same full-design rating and scales it by its
                # already-defined zone capacity share. This is not an input
                # override in the caller's IDF.
                for _, coil, field in coils:
                    key = (coil.idd.name.casefold(), _name(coil).casefold())
                    data["components"][(*key, f"design size {field.lower()} [w]")] = capacity
                    data["components"][(*key, "design size rated air flow rate [m3/s]")] = flow
            self.applied.append((zone, terminal, fan))
        return data

    def reconcile(self) -> None:

        # Q1 may reduce a terminal's cooling and heating shares independently.
        # Install one physically consistent final coil rating and fan flow.
        for zone, terminal, fan in self.applied:
            if terminal.idd.name == self.VRF:
                coils = self._coils(terminal)
                capacities = [coil[field] for _, coil, field in coils]
                flows = [terminal[f"{mode} Supply Air Flow Rate"] for mode in self.MODES]
                if capacities and all(_positive(v) for v in capacities + flows):
                    capacity, flow = self._set_vrf(terminal, fan, max(capacities), max(flows), self._outdoor_flow(terminal))
                    for mode, coil, field in coils:
                        self.changes.append(("airflow", zone, mode, coil.idd.name, _name(coil), "autosize", capacity))
            flow_field = "Maximum Supply Air Flow Rate" if terminal.idd.name == self.FCU else "Heating Supply Air Flow Rate"
            self.changes.append(("airflow", zone, "Supply", terminal.idd.name, _name(terminal), "autosize", terminal[flow_field]))

