
# ------------------------------------------------------------------------ #
#                                  MODULES                                 #
# ------------------------------------------------------------------------ #

# built-in modules
from __future__ import annotations
import math
from abc    import (
    ABC           ,
    abstractmethod,
)
from enum        import Enum
from typing      import (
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
from ..constants import Unit
from .profile import (
    Schedule    ,
    ScheduleType,
)
from .construction import (
    Material,
    Layer,
)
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


class SourceSystem(ABC):

    
    @abstractmethod
    def to_idf_object(self) -> list[IdfObject]: ...
    
    """ idf-related naming rules
    """
    
    @property
    def idf_objname(self) -> str:
        return f"{type(self).__name__}_named_{self.name}"
    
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
        ) -> None:
        
        # user properties
        self.name = name
        
        # fundamental properties
        self.fuel = Fuel(fuel)
        self.heating_cop = heating_cop
        self.cooling_cop = cooling_cop
        self.heating_capacity = heating_capacity
        self.cooling_capacity = cooling_capacity      
    
    """ idf-related
    """  
    
    @property
    def idf_objtypename(self) -> str: 
        return "AirConditioner:VariableRefrigerantFlow"
    
    def to_idf_object(self) -> list[IdfObject]:
    
        curve_obj = [
            # Cooling capacity related
            IdfObject("Curve:Biquadratic",[
                f"Curve_for_{self.idf_objname}:CoolingCapaMF_LowTemp",
                0.576882692, 0.017447952, 0.000583269, -1.76324E-06, -7.474E-09, -1.30413E-07,
                15, 24, -5, 23, None, None, "Temperature", "Temperature", "Dimensionless",
            ]),
            IdfObject("Curve:Cubic",[
                f"Curve_for_{self.idf_objname}:CoolingCapaBoundary",
                25.73473775, -0.03150043, -0.01416595, 0,
                11, 30, None, None, "Temperature",
            ]),
            IdfObject("Curve:Biquadratic",[
                f"Curve_for_{self.idf_objname}:CoolingCapaMF_HighTemp",
                0.6867358, 0.0207631, 0.0005447, -0.0016218, -4.259E-07, -0.0003392,
                15, 24, 16, 43, None, None, "Temperature", "Temperature", "Dimensionless",
            ]),
            # Cooling EIR related
            IdfObject("Curve:Biquadratic",[
                f"Curve_for_{self.idf_objname}:CoolingEIRMF_LowTemp",
                0.989010541, -0.02347967, 0.000199711, 0.005968336, -1.0289E-07, -0.00015686,
                15, 24, -5, 23, None, None, "Temperature", "Temperature", "Dimensionless",
            ]),
            IdfObject("Curve:Cubic",[
                f"Curve_for_{self.idf_objname}:CoolingEIRBoundary",
                25.73473775, -0.03150043, -0.01416595, 0,
                15, 24, None, None, "Temperature",
            ]),
            IdfObject("Curve:Biquadratic",[
                f"Curve_for_{self.idf_objname}:CoolingEIRMF_HighTemp",
                0.14351470, 0.01860035, -0.0003954, 0.02485219, 0.00016329, -0.0006244,
                15, 24, 16, 43, None, None, "Temperature", "Temperature", "Dimensionless",
            ]),
            IdfObject("Curve:Cubic",[
                f"Curve_for_{self.idf_objname}:CoolingEIRMF_LowPLR",
                0.4628123, -1.0402406, 2.17490997, -0.5974817,
                0, 1, None, None, "Temperature", "Capacity",
            ]),
            IdfObject("Curve:Linear",[
                f"Curve_for_{self.idf_objname}:CoolingEIRMF_HighPLR",
                1.0, 0.0,
                1.0, 1.5,
            ]),
            # Cooling multi-unit related
            IdfObject("Curve:Linear",[
                f"Curve_for_{self.idf_objname}:CoolingCombCorrection",
                0.618055, 0.381945,
                1.0, 1.5,
            ]),
            IdfObject("Curve:Linear",[
                f"Curve_for_{self.idf_objname}:CoolingPLRCorrelation",
                0.85, 0.15,
                0.0, 1.0,
            ]),
            # Heating capacity related
            IdfObject("Curve:Biquadratic",[
                f"Curve_for_{self.idf_objname}:HeatingCapaMF_LowTemp",
                1.014599599, -0.002506703, -0.000141599, 0.026931595, 1.83538E-06, -0.000358147,
                15, 27, -20, 15, None, None, "Temperature", "Temperature", "Dimensionless",
            ]),
            IdfObject("Curve:Cubic",[
                f"Curve_for_{self.idf_objname}:HeatingCapaBoundary",
                -7.6000882, 3.05090016, -0.1162844, 0.0,
                15, 27, None, None, "Temperature",
            ]),
            IdfObject("Curve:Biquadratic",[
                f"Curve_for_{self.idf_objname}:HeatingCapaMF_HighTemp",
                1.161134821, 0.027478868, -0.00168795, 0.001783378, 2.03208E-06, -6.8969E-05,
                15, 27, -10, 15, None, None, "Temperature", "Temperature", "Dimensionless",
            ]),
            # Heating EIR related
            IdfObject("Curve:Biquadratic",[
                f"Curve_for_{self.idf_objname}:HeatingEIRMF_LowTemp",
                0.87465501, -0.01319754, 0.00110307, -0.0133118, 0.00089017, -0.00012766,
                15, 27, -20, 12, None, None, "Temperature", "Temperature", "Dimensionless",
            ]),
            IdfObject("Curve:Cubic",[
                f"Curve_for_{self.idf_objname}:HeatingEIRBoundary",
                -7.6000882, 3.05090016, -0.1162844, 0.0,
                15, 27, -20, 15, "Temperature",
            ]),
            IdfObject("Curve:Biquadratic",[
                f"Curve_for_{self.idf_objname}:HeatingEIRMF_HighTemp",
                2.504005146, -0.05736767, 4.07336E-05, -0.12959669, 0.00135839, 0.00317047,
                15, 27, -10, 15, None, None, "Temperature", "Temperature", "Dimensionless",
            ]),
            IdfObject("Curve:Cubic",[
                f"Curve_for_{self.idf_objname}:HeatingEIRMF_LowPLR",
                0.1400093, 0.6415002, 0.1339047, 0.0845859,
                0, 1, None, None, "Dimensionless", "Dimensionless",
            ]),
            IdfObject("Curve:Quadratic",[
                f"Curve_for_{self.idf_objname}:HeatingEIRMF_HighPLR",
                2.4294355, -2.235887, 0.8064516,
                1.0, 1.5,
            ]),
            # Heating multi-unit related
            IdfObject("Curve:Linear",[
                f"Curve_for_{self.idf_objname}:HeatingCombCorrection",
                0.96034, 0.03966,
                1.0, 1.5,
            ]),
            IdfObject("Curve:Linear",[
                f"Curve_for_{self.idf_objname}:HeatingPLRCorrelation",
                0.85, 0.15,
                0.0, 1.0,
            ]),
        ]
        
        demand_listobj = [
            IdfObject("ZoneTerminalUnitList",{
                "Zone Terminal Unit List Name": self.idf_terminalunitlistname
            })
        ]
        
        outdoor_obj = [
            IdfObject("AirConditioner:VariableRefrigerantFlow",{
                # specifications
                "Heat Pump Name": self.idf_objname,
                "Availability Schedule Name": "ALLON",
                "Gross Rated Total Cooling Capacity": self.cooling_capacity if self.cooling_capacity is not None else "autosize",
                "Gross Rated Cooling COP": self.cooling_cop,
                "Fuel Type": self.fuel.value,
                # Cooling Curves
                "Cooling Capacity Ratio Modifier Function of Low Temperature Curve Name": f"Curve_for_{self.idf_objname}:CoolingCapaMF_LowTemp",
                "Cooling Capacity Ratio Boundary Curve Name": f"Curve_for_{self.idf_objname}:CoolingCapaBoundary",
                "Cooling Capacity Ratio Modifier Function of High Temperature Curve Name": f"Curve_for_{self.idf_objname}:CoolingCapaMF_HighTemp",
                "Cooling Energy Input Ratio Modifier Function of Low Temperature Curve Name": f"Curve_for_{self.idf_objname}:CoolingEIRMF_LowTemp",
                "Cooling Energy Input Ratio Boundary Curve Name": f"Curve_for_{self.idf_objname}:CoolingEIRBoundary",
                "Cooling Energy Input Ratio Modifier Function of High Temperature Curve Name": f"Curve_for_{self.idf_objname}:CoolingEIRMF_HighTemp",
                "Cooling Energy Input Ratio Modifier Function of Low Part-Load Ratio Curve Name": f"Curve_for_{self.idf_objname}:CoolingEIRMF_LowPLR",
                "Cooling Energy Input Ratio Modifier Function of High Part-Load Ratio Curve Name": f"Curve_for_{self.idf_objname}:CoolingEIRMF_HighPLR",
                "Cooling Combination Ratio Correction Factor Curve Name": f"Curve_for_{self.idf_objname}:CoolingCombCorrection",
                "Cooling Part-Load Fraction Correlation Curve Name": f"Curve_for_{self.idf_objname}:CoolingPLRCorrelation",
                # Heating Curves
                "Gross Rated Heating Capacity": self.heating_capacity if self.heating_capacity is not None else "autosize",
                "Gross Rated Heating COP": self.heating_cop,
                "Heating Capacity Ratio Modifier Function of Low Temperature Curve Name": f"Curve_for_{self.idf_objname}:HeatingCapaMF_LowTemp",
                "Heating Capacity Ratio Boundary Curve Name": f"Curve_for_{self.idf_objname}:HeatingCapaBoundary",
                "Heating Capacity Ratio Modifier Function of High Temperature Curve Name": f"Curve_for_{self.idf_objname}:HeatingCapaMF_HighTemp",
                "Heating Energy Input Ratio Modifier Function of Low Temperature Curve Name": f"Curve_for_{self.idf_objname}:HeatingEIRMF_LowTemp",
                "Heating Energy Input Ratio Boundary Curve Name": f"Curve_for_{self.idf_objname}:HeatingEIRBoundary",
                "Heating Energy Input Ratio Modifier Function of High Temperature Curve Name": f"Curve_for_{self.idf_objname}:HeatingEIRMF_HighTemp",
                "Heating Energy Input Ratio Modifier Function of Low Part-Load Ratio Curve Name": f"Curve_for_{self.idf_objname}:HeatingEIRMF_LowPLR",
                "Heating Energy Input Ratio Modifier Function of High Part-Load Ratio Curve Name": f"Curve_for_{self.idf_objname}:HeatingEIRMF_HighPLR",
                "Heating Combination Ratio Correction Factor Curve Name": f"Curve_for_{self.idf_objname}:HeatingCombCorrection",
                "Heating Part-Load Fraction Correlation Curve Name": f"Curve_for_{self.idf_objname}:HeatingPLRCorrelation",
                # others
                "Master Thermostat Priority Control Type": "LoadPriority",
                # connections
                "Zone Terminal Unit List Name": self.idf_terminalunitlistname,
            })
        ]
        
        return curve_obj + demand_listobj + outdoor_obj


class CompressorType(str, Enum):
    
    TURBO         = "turbo"
    SCREW         = "screw"
    RECIPROCATING = "reciprocating"
    
    def __str__(self) -> str:
        return self.value

    def to_idf_curve_object(self, chiller:Chiller) -> list[IdfObject]:
        
        match self.value:
            case "turbo"        : return [
                IdfObject("Curve:Biquadratic", [
                    f"Curve_for_{chiller.idf_objname}:CoolingCapaTemp",
                    0.257183345, 0.038794102, -0.00021648, 0.046738887, -0.000940235, -0.000342491,
                    5, 10, 24, 35,
                ]),
                IdfObject("Curve:Biquadratic", [
                    f"Curve_for_{chiller.idf_objname}:CoolingCOPTemp",
                    0.933678591, -0.058199196, 0.00449937, 0.002429466, 0.000485893, -0.001214733,
                    5, 10, 24, 35,
                ]),
                IdfObject("Curve:Quadratic", [
                    f"Curve_for_{chiller.idf_objname}:CoolingCOPPLR",
                    0.222903, 0.313387, 0.46371,
                    0, 1,
                ]),
            ]
            
            case "screw"        : return [
                IdfObject("Curve:Biquadratic", [
                    f"Curve_for_{chiller.idf_objname}:CoolingCapaTemp",
                    0.907133913, 0.029260566, -0.00036511, -0.000971992, -0.0000906018, 0.000252984,
                    0, 10, 0, 50,
                ]),
                IdfObject("Curve:Biquadratic", [
                    f"Curve_for_{chiller.idf_objname}:CoolingCOPTemp",
                    0.392011698, -0.024908656, -0.001031643, 0.01429376, 0.000406631, -0.000765035,
                    0, 20, 0, 50,
                ]),
                IdfObject("Curve:Bicubic", [
                    f"Curve_for_{chiller.idf_objname}:CoolingCOPPLR",
                    0.044612112, 0.023594163, 0.0000619872, -0.353684198, 1.797965254, -0.0272333223, 0, -0.467387755, 0, 0,
                    14.56, 34.97, 0.18, 1.03,
                ]),
            ]
            
            case "reciprocating": return [
                IdfObject("Curve:Biquadratic", [
                    f"Curve_for_{chiller.idf_objname}:CoolingCapaTemp",
                    0.9441897, 0.03371079, 0.00009756685, -0.003220573, -0.00004917369, -0.0001775717,
                    5.56, 10, 23.89, 35,
                ]),
                IdfObject("Curve:Biquadratic", [
                    f"Curve_for_{chiller.idf_objname}:CoolingCOPTemp",
                    0.727387, -0.01189276, 0.0005411677, 0.001879294, 0.0004734664, -0.000711485,
                    5.56, 10, 23.89, 35,
                ]),
                IdfObject("Curve:Quadratic", [
                    f"Curve_for_{chiller.idf_objname}:CoolingCOPPLR",
                    0.04146742, 0.6543795, 0.3044125,
                    0.25, 1.01,
                ]),
            ]
    
class Chiller(SourceSystem):
    
    def __init__(self,
        name        :str               ,
        cop         :int|float         ,
        capacity    :int|float|None    ,
        compressor  :str|CompressorType,
        coolingtower:CoolingTower      ,
        *,
        pump_efficiency:int|float=0.9,
        setpoint_temperature:int|float=6,
        ) -> None:
        
        # user properties
        self.name = name
        
        # fundamental properties
        self.cop        = cop
        self.capacity   = capacity
        self.compressor = CompressorType(compressor)
        
        # connected source
        self.coolingtower = coolingtower
        
        # additional properties
        self.pump_efficiency = pump_efficiency
        self.setpoint_temperature = setpoint_temperature
        
    @property
    def idf_objtypename(self) -> str: 
        return "Chiller:Electric:EIR"
    

    def to_idf_object(self) -> list[IdfObject]:
        
        curve_obj = self.compressor.to_idf_curve_object(self)
        
        component_obj = self.coolingtower.to_idf_object(self) + [
            IdfObject(self.idf_objtypename, {
                "Name": self.idf_objname,
                "Reference Capacity": self.capacity if self.capacity is not None else "autosize",
                "Reference COP"     : self.cop,
                "Reference Chilled Water Flow Rate"  : "autosize",
                "Reference Condenser Fluid Flow Rate": "autosize",
                "Cooling Capacity Function of Temperature Curve Name"                          : f"Curve_for_{self.idf_objname}:CoolingCapaTemp",
                "Electric Input to Cooling Output Ratio Function of Temperature Curve Name"    : f"Curve_for_{self.idf_objname}:CoolingCOPTemp",
                "Electric Input to Cooling Output Ratio Function of Part Load Ratio Curve Name": f"Curve_for_{self.idf_objname}:CoolingCOPPLR",
                "Chilled Water Inlet Node Name" : f"{self.idf_objname} ChilledWater InletNode" ,
                "Chilled Water Outlet Node Name": f"{self.idf_objname} ChilledWater OutletNode",
                "Condenser Inlet Node Name" : f"{self.idf_objname} Condenser InletNode" ,
                "Condenser Outlet Node Name": f"{self.idf_objname} Condenser OutletNode",
                "Condenser Type": "WaterCooled",
            }, ignore_default=True),
            IdfObject("Pump:VariableSpeed",{
                "Name": f"VSDPump_for_{self.idf_objname}",
                "Inlet Node Name" : f"VSDPump_for_{self.idf_objname} Water InletNode" ,
                "Outlet Node Name": f"VSDPump_for_{self.idf_objname} Water OutletNode",
                "Design Maximum Flow Rate": "autosize",
                "Motor Efficiency": self.pump_efficiency,
                "Design Power Consumption": "autosize",
            }, ignore_default=False),
        ]
        
        non_functional_pipes = [
            # supply
            IdfObject("Pipe:Adiabatic",{
                "Name": f"{self.idf_loopname} Supply Bypass Pipe",
                "Inlet Node Name": f"{self.idf_loopname} Supply Bypass Pipe InletNode",
                "Outlet Node Name": f"{self.idf_loopname} Supply Bypass Pipe OutletNode",
            }, ignore_default=False),
            IdfObject("Pipe:Adiabatic",{
                "Name": f"{self.idf_loopname} Supply Outlet Pipe",
                "Inlet Node Name": f"{self.idf_loopname} Supply Outlet Pipe InletNode",
                "Outlet Node Name": f"{self.idf_loopname} Supply Outlet Pipe OutletNode",
            }, ignore_default=False),
            # demand
            IdfObject("Pipe:Adiabatic",{
                "Name": f"{self.idf_loopname} Demand Inlet Pipe",
                "Inlet Node Name": f"{self.idf_loopname} Demand Inlet Pipe InletNode",
                "Outlet Node Name": f"{self.idf_loopname} Demand Inlet Pipe OutletNode",
            }, ignore_default=False),
            IdfObject("Pipe:Adiabatic",{
                "Name": f"{self.idf_loopname} Demand Bypass Pipe",
                "Inlet Node Name": f"{self.idf_loopname} Demand Bypass Pipe InletNode",
                "Outlet Node Name": f"{self.idf_loopname} Demand Bypass Pipe OutletNode",
            }, ignore_default=False),
            IdfObject("Pipe:Adiabatic",{
                "Name": f"{self.idf_loopname} Demand Outlet Pipe",
                "Inlet Node Name": f"{self.idf_loopname} Demand Outlet Pipe InletNode",
                "Outlet Node Name": f"{self.idf_loopname} Demand Outlet Pipe OutletNode",
            }, ignore_default=False),
        ]
        
        branches = [
            # supply
            IdfObject("Branch",{
                "Name": f"{self.idf_loopname} Supply Inlet",
                "Component 1 Object Type": "Pump:VariableSpeed",
                "Component 1 Name": f"VSDPump_for_{self.idf_objname}",
                "Component 1 Inlet Node Name" : f"VSDPump_for_{self.idf_objname} Water InletNode" ,
                "Component 1 Outlet Node Name": f"VSDPump_for_{self.idf_objname} Water OutletNode",
            }, ignore_default=False),
            IdfObject("Branch",{
                "Name": f"{self.idf_loopname} Supply Bypass",
                "Component 1 Object Type": "Pipe:Adiabatic",
                "Component 1 Name": f"{self.idf_loopname} Supply Bypass Pipe",
                "Component 1 Inlet Node Name" : f"{self.idf_loopname} Supply Bypass Pipe InletNode" ,
                "Component 1 Outlet Node Name": f"{self.idf_loopname} Supply Bypass Pipe OutletNode",
            }, ignore_default=False),
            IdfObject("Branch",{
                "Name": f"{self.idf_loopname} Supply MainComponent",
                "Component 1 Object Type": self.idf_objtypename,
                "Component 1 Name": self.idf_objname,
                "Component 1 Inlet Node Name" : f"{self.idf_objname} ChilledWater InletNode" ,
                "Component 1 Outlet Node Name": f"{self.idf_objname} ChilledWater OutletNode",
            }, ignore_default=False),
            IdfObject("Branch",{
                "Name": f"{self.idf_loopname} Supply Outlet",
                "Component 1 Object Type": "Pipe:Adiabatic",
                "Component 1 Name": f"{self.idf_loopname} Supply Outlet Pipe",
                "Component 1 Inlet Node Name" : f"{self.idf_loopname} Supply Outlet Pipe InletNode" ,
                "Component 1 Outlet Node Name": f"{self.idf_loopname} Supply Outlet Pipe OutletNode",
            }, ignore_default=False),
            # supply: list
            IdfObject("BranchList", {
               "Name": self.idf_supplybranchlistname,
               "Branch 1 Name": f"{self.idf_loopname} Supply Inlet",
               "Branch 2 Name": f"{self.idf_loopname} Supply Bypass",
               "Branch 3 Name": f"{self.idf_loopname} Supply MainComponent",
               "Branch 4 Name": f"{self.idf_loopname} Supply Outlet",
            }, ignore_default=False),
            # demand
            IdfObject("Branch",{
                "Name": f"{self.idf_loopname} Demand Inlet",
                "Component 1 Object Type": "Pipe:Adiabatic",
                "Component 1 Name": f"{self.idf_loopname} Demand Inlet Pipe",
                "Component 1 Inlet Node Name" : f"{self.idf_loopname} Demand Inlet Pipe InletNode" ,
                "Component 1 Outlet Node Name": f"{self.idf_loopname} Demand Inlet Pipe OutletNode",
            }, ignore_default=False),
            IdfObject("Branch",{
                "Name": f"{self.idf_loopname} Demand Bypass",
                "Component 1 Object Type": "Pipe:Adiabatic",
                "Component 1 Name": f"{self.idf_loopname} Demand Bypass Pipe",
                "Component 1 Inlet Node Name" : f"{self.idf_loopname} Demand Bypass Pipe InletNode" ,
                "Component 1 Outlet Node Name": f"{self.idf_loopname} Demand Bypass Pipe OutletNode",
            }, ignore_default=False),
            IdfObject("Branch",{
                "Name": f"{self.idf_loopname} Demand Outlet",
                "Component 1 Object Type": "Pipe:Adiabatic",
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
        
        connectors = [
            # supply
            IdfObject("Connector:Splitter", {
                "Name": self.idf_supplysplittername,
                "Inlet Branch Name": f"{self.idf_loopname} Supply Inlet",
                "Outlet Branch 1 Name": f"{self.idf_loopname} Supply MainComponent",
                "Outlet Branch 2 Name": f"{self.idf_loopname} Supply Bypass",
            }, ignore_default=False),
            IdfObject("Connector:Mixer", {
                "Name": self.idf_supplymixername,
                "Outlet Branch Name": f"{self.idf_loopname} Supply Outlet",
                "Inlet Branch 1 Name": f"{self.idf_loopname} Supply MainComponent",
                "Inlet Branch 2 Name": f"{self.idf_loopname} Supply Bypass",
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
        
        loop_controls = [
            # load distribution
            IdfObject("PlantEquipmentList", {
                "Name": f"{self.idf_loopname} EquipmentList",
                "Equipment 1 Object Type": self.idf_objtypename,
                "Equipment 1 Name": self.idf_objname
            }, ignore_default=False),
            IdfObject("PlantEquipmentOperation:CoolingLoad", {
                "Name": f"{self.idf_loopname} Operation",
                "Load Range 1 Lower Limit":    0,
                "Load Range 1 Upper Limit": 1E20,
                "Range 1 Equipment List Name": f"{self.idf_loopname} EquipmentList",
            }, ignore_default=False),
            IdfObject("PlantEquipmentOperationSchemes", {
                "Name": f"{self.idf_loopname} OperationScheme",
                "Control Scheme 1 Object Type": "PlantEquipmentOperation:CoolingLoad",
                "Control Scheme 1 Name": f"{self.idf_loopname} Operation",
                "Control Scheme 1 Schedule Name": "ALLON"
            }, ignore_default=False),
            # setpoint
            IdfObject("Schedule:Constant", {
                "Name": f"{self.idf_loopname} SetpointTemperature",
                "Hourly Value": self.setpoint_temperature
            }, ignore_default=False),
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
        
        loop = [
            IdfObject("PlantLoop", {
                "Name": self.idf_loopname,
                "Plant Equipment Operation Scheme Name": f"{self.idf_loopname} OperationScheme",
                "Loop Temperature Setpoint Node Name": f"{self.idf_loopname} Supply Outlet Pipe OutletNode",
                "Maximum Loop Temperature": 80,
                "Minimum Loop Temperature": 0.1,
                "Maximum Loop Flow Rate":"autosize",
                "Plant Side Inlet Node Name" : f"VSDPump_for_{self.idf_objname} Water InletNode",
                "Plant Side Outlet Node Name": f"{self.idf_loopname} Supply Outlet Pipe OutletNode",
                "Plant Side Branch List Name": self.idf_supplybranchlistname,
                "Plant Side Connector List Name": f"{self.idf_loopname} Supply Connectors",
                "Demand Side Inlet Node Name" : f"{self.idf_loopname} Demand Inlet Pipe InletNode",
                "Demand Side Outlet Node Name": f"{self.idf_loopname} Demand Outlet Pipe OutletNode",
                "Demand Side Branch List Name": self.idf_demandbranchlistname,
                "Demand Side Connector List Name": f"{self.idf_loopname} Demand Connectors",
                "Availability Manager List Name": f"{self.idf_loopname} AvailabilityManagerAssignmentList"
            }, ignore_default=False),
            IdfObject("Sizing:Plant",{
                "Plant or Condenser Loop Name": self.idf_loopname,
                "Loop Type": "Cooling",
                "Design Loop Exit Temperature": 6,
                "Loop Design Temperature Difference": 4,
            })
        ]
        
        return curve_obj + component_obj + non_functional_pipes + branches + connectors + loop_controls + loop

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
    
    def idf_get_objname(self, chiller:Chiller) -> str:
        return f"CT_for_{chiller.idf_objname}"
    
    def idf_get_loopname(self, chiller:Chiller) -> str:
        return f"Loop_for_{self.idf_get_objname(chiller)}"
    
    def idf_get_demandbranchlistname(self, chiller:Chiller) -> str:
        return f"{self.idf_get_loopname(chiller)} Demand BranchList"
    
    def idf_get_demandsplittername(self, chiller:Chiller) -> str:
        return f"{self.idf_get_loopname(chiller)} Demand Splitter"
    
    def idf_get_demandmixername(self, chiller:Chiller) -> str:
        return f"{self.idf_get_loopname(chiller)} Demand Mixer"

    def idf_get_supplybranchlistname(self, chiller:Chiller) -> str:
        return f"{self.idf_get_loopname(chiller)} Supply BranchList"

    def idf_get_supplysplittername(self, chiller:Chiller) -> str:
        return f"{self.idf_get_loopname(chiller)} Supply Splitter"

    def idf_get_supplymixername(self, chiller:Chiller) -> str:
        return f"{self.idf_get_loopname(chiller)} Supply Mixer"
    
    
    @property
    @abstractmethod
    def idf_objtypename(self) -> str: ...
    
    @abstractmethod
    def to_idf_main_object(self, chiller:Chiller) -> list[IdfObject]:
        ...
    
    def to_idf_object(self, chiller:Chiller) -> list[IdfObject]:
        
        component_obj = self.to_idf_main_object(chiller) + [
            IdfObject("Pump:VariableSpeed",{
                "Name": f"VSDPump_for_{self.idf_get_objname(chiller)}",
                "Inlet Node Name" : f"VSDPump_for_{self.idf_get_objname(chiller)} Water InletNode" ,
                "Outlet Node Name": f"VSDPump_for_{self.idf_get_objname(chiller)} Water OutletNode",
                "Design Maximum Flow Rate": "autosize",
                "Motor Efficiency": self.pump_efficiency,
                "Design Power Consumption": "autosize",
            }, ignore_default=False),
        ]
        
        non_functional_pipes = [
            # supply
            IdfObject("Pipe:Adiabatic",{
                "Name": f"{self.idf_get_loopname(chiller)} Supply Outlet Pipe",
                "Inlet Node Name": f"{self.idf_get_loopname(chiller)} Supply Outlet Pipe InletNode",
                "Outlet Node Name": f"{self.idf_get_loopname(chiller)} Supply Outlet Pipe OutletNode",
            }, ignore_default=False),
            # demand
            IdfObject("Pipe:Adiabatic",{
                "Name": f"{self.idf_get_loopname(chiller)} Demand Inlet Pipe",
                "Inlet Node Name": f"{self.idf_get_loopname(chiller)} Demand Inlet Pipe InletNode",
                "Outlet Node Name": f"{self.idf_get_loopname(chiller)} Demand Inlet Pipe OutletNode",
            }, ignore_default=False),
            IdfObject("Pipe:Adiabatic",{
                "Name": f"{self.idf_get_loopname(chiller)} Demand Bypass Pipe",
                "Inlet Node Name": f"{self.idf_get_loopname(chiller)} Demand Bypass Pipe InletNode",
                "Outlet Node Name": f"{self.idf_get_loopname(chiller)} Demand Bypass Pipe OutletNode",
            }, ignore_default=False),
            IdfObject("Pipe:Adiabatic",{
                "Name": f"{self.idf_get_loopname(chiller)} Demand Outlet Pipe",
                "Inlet Node Name": f"{self.idf_get_loopname(chiller)} Demand Outlet Pipe InletNode",
                "Outlet Node Name": f"{self.idf_get_loopname(chiller)} Demand Outlet Pipe OutletNode",
            }, ignore_default=False),
        ]
        
        branches = [
            # supply
            IdfObject("Branch",{
                "Name": f"{self.idf_get_loopname(chiller)} Supply Inlet",
                "Component 1 Object Type": "Pump:VariableSpeed",
                "Component 1 Name": f"VSDPump_for_{self.idf_get_objname(chiller)}",
                "Component 1 Inlet Node Name" : f"VSDPump_for_{self.idf_get_objname(chiller)} Water InletNode" ,
                "Component 1 Outlet Node Name": f"VSDPump_for_{self.idf_get_objname(chiller)} Water OutletNode",
            }, ignore_default=False),
            IdfObject("Branch",{
                "Name": f"{self.idf_get_loopname(chiller)} Supply MainComponent",
                "Component 1 Object Type": self.idf_objtypename,
                "Component 1 Name": self.idf_get_objname(chiller),
                "Component 1 Inlet Node Name" : f"{self.idf_get_objname(chiller)} Water InletNode" ,
                "Component 1 Outlet Node Name": f"{self.idf_get_objname(chiller)} Water OutletNode",
            }, ignore_default=False),
            IdfObject("Branch",{
                "Name": f"{self.idf_get_loopname(chiller)} Supply Outlet",
                "Component 1 Object Type": "Pipe:Adiabatic",
                "Component 1 Name": f"{self.idf_get_loopname(chiller)} Supply Outlet Pipe",
                "Component 1 Inlet Node Name" : f"{self.idf_get_loopname(chiller)} Supply Outlet Pipe InletNode" ,
                "Component 1 Outlet Node Name": f"{self.idf_get_loopname(chiller)} Supply Outlet Pipe OutletNode",
            }, ignore_default=False),
            # supply: list
            IdfObject("BranchList", {
               "Name": self.idf_get_supplybranchlistname(chiller),
               "Branch 1 Name": f"{self.idf_get_loopname(chiller)} Supply Inlet",
               "Branch 2 Name": f"{self.idf_get_loopname(chiller)} Supply MainComponent",
               "Branch 3 Name": f"{self.idf_get_loopname(chiller)} Supply Outlet",
            }, ignore_default=False),
            # demand
            IdfObject("Branch",{
                "Name": f"{self.idf_get_loopname(chiller)} Demand Inlet",
                "Component 1 Object Type": "Pipe:Adiabatic",
                "Component 1 Name": f"{self.idf_get_loopname(chiller)} Demand Inlet Pipe",
                "Component 1 Inlet Node Name" : f"{self.idf_get_loopname(chiller)} Demand Inlet Pipe InletNode" ,
                "Component 1 Outlet Node Name": f"{self.idf_get_loopname(chiller)} Demand Inlet Pipe OutletNode",
            }, ignore_default=False),
            IdfObject("Branch",{
                "Name": f"{self.idf_get_loopname(chiller)} Demand Bypass",
                "Component 1 Object Type": "Pipe:Adiabatic",
                "Component 1 Name": f"{self.idf_get_loopname(chiller)} Demand Bypass Pipe",
                "Component 1 Inlet Node Name" : f"{self.idf_get_loopname(chiller)} Demand Bypass Pipe InletNode" ,
                "Component 1 Outlet Node Name": f"{self.idf_get_loopname(chiller)} Demand Bypass Pipe OutletNode",
            }, ignore_default=False),
            IdfObject("Branch",{
                "Name": f"{self.idf_get_loopname(chiller)} Demand MainChiller",
                "Component 1 Object Type": chiller.idf_objtypename,
                "Component 1 Name": chiller.idf_objname,
                "Component 1 Inlet Node Name" : f"{chiller.idf_objname} Condenser InletNode",
                "Component 1 Outlet Node Name": f"{chiller.idf_objname} Condenser OutletNode",
            }, ignore_default=False),
            IdfObject("Branch",{
                "Name": f"{self.idf_get_loopname(chiller)} Demand Outlet",
                "Component 1 Object Type": "Pipe:Adiabatic",
                "Component 1 Name": f"{self.idf_get_loopname(chiller)} Demand Outlet Pipe",
                "Component 1 Inlet Node Name" : f"{self.idf_get_loopname(chiller)} Demand Outlet Pipe InletNode" ,
                "Component 1 Outlet Node Name": f"{self.idf_get_loopname(chiller)} Demand Outlet Pipe OutletNode",
            }, ignore_default=False),
            # demand: list
            IdfObject("BranchList", {
               "Name": self.idf_get_demandbranchlistname(chiller),
               "Branch 1 Name": f"{self.idf_get_loopname(chiller)} Demand Inlet",
               "Branch 2 Name": f"{self.idf_get_loopname(chiller)} Demand Bypass",
               "Branch 3 Name": f"{self.idf_get_loopname(chiller)} Demand MainChiller",
               "Branch 4 Name": f"{self.idf_get_loopname(chiller)} Demand Outlet",
            }, ignore_default=False),
        ]
        
        connectors = [
            # supply
            IdfObject("Connector:Splitter", {
                "Name": self.idf_get_supplysplittername(chiller),
                "Inlet Branch Name": f"{self.idf_get_loopname(chiller)} Supply Inlet",
                "Outlet Branch 1 Name": f"{self.idf_get_loopname(chiller)} Supply MainComponent",
            }, ignore_default=False),
            IdfObject("Connector:Mixer", {
                "Name": self.idf_get_supplymixername(chiller),
                "Outlet Branch Name": f"{self.idf_get_loopname(chiller)} Supply Outlet",
                "Inlet Branch 1 Name": f"{self.idf_get_loopname(chiller)} Supply MainComponent",
            }, ignore_default=False),
            IdfObject("ConnectorList",{
                "Name": f"{self.idf_get_loopname(chiller)} Supply Connectors",
                "Connector 1 Object Type": "Connector:Splitter",
                "Connector 1 Name"       : self.idf_get_supplysplittername(chiller),
                "Connector 2 Object Type": "Connector:Mixer",
                "Connector 2 Name"       : self.idf_get_supplymixername(chiller),
            }, ignore_default=False),
            # demand
            IdfObject("Connector:Splitter", {
                "Name": self.idf_get_demandsplittername(chiller),
                "Inlet Branch Name": f"{self.idf_get_loopname(chiller)} Demand Inlet",
                "Outlet Branch 1 Name": f"{self.idf_get_loopname(chiller)} Demand Bypass",
                "Outlet Branch 2 Name": f"{self.idf_get_loopname(chiller)} Demand MainChiller",
            }, ignore_default=False),
            IdfObject("Connector:Mixer", {
                "Name": self.idf_get_demandmixername(chiller),
                "Outlet Branch Name": f"{self.idf_get_loopname(chiller)} Demand Outlet",
                "Inlet Branch 1 Name": f"{self.idf_get_loopname(chiller)} Demand Bypass",
                "Inlet Branch 2 Name": f"{self.idf_get_loopname(chiller)} Demand MainChiller",
            }, ignore_default=False),
            IdfObject("ConnectorList",{
                "Name": f"{self.idf_get_loopname(chiller)} Demand Connectors",
                "Connector 1 Object Type": "Connector:Splitter",
                "Connector 1 Name"       : self.idf_get_demandsplittername(chiller),
                "Connector 2 Object Type": "Connector:Mixer",
                "Connector 2 Name"       : self.idf_get_demandmixername(chiller),
            }, ignore_default=False),
        ]
        
        loop_controls = [
            # load distribution
            IdfObject("CondenserEquipmentList", {
                "Name": f"{self.idf_get_loopname(chiller)} EquipmentList",
                "Equipment 1 Object Type": self.idf_objtypename,
                "Equipment 1 Name": self.idf_get_objname(chiller),
            }, ignore_default=False),
            IdfObject("PlantEquipmentOperation:CoolingLoad", {
                "Name": f"{self.idf_get_loopname(chiller)} Operation",
                "Load Range 1 Lower Limit":    0,
                "Load Range 1 Upper Limit": 1E20,
                "Range 1 Equipment List Name": f"{self.idf_get_loopname(chiller)} EquipmentList",
            }, ignore_default=False),
            IdfObject("CondenserEquipmentOperationSchemes", {
                "Name": f"{self.idf_get_loopname(chiller)} OperationScheme",
                "Control Scheme 1 Object Type": "PlantEquipmentOperation:CoolingLoad",
                "Control Scheme 1 Name": f"{self.idf_get_loopname(chiller)} Operation",
                "Control Scheme 1 Schedule Name": "ALLON"
            }, ignore_default=False),
            # setpoint
            IdfObject("SetpointManager:FollowOutdoorAirTemperature", {
                "Name":  f"{self.idf_get_loopname(chiller)} SetpointManager",
                "Offset Temperature Difference": 1.5,
                "Maximum Setpoint Temperature": 50,
                "Minimum Setpoint Temperature": 20,
                "Setpoint Node or NodeList Name": f"{self.idf_get_loopname(chiller)} Supply Outlet Pipe OutletNode",     
            }, ignore_default=False),
        ]
        
        loop = [
            IdfObject("CondenserLoop", {
                "Name": self.idf_get_loopname(chiller),
                "Condenser Equipment Operation Scheme Name": f"{self.idf_get_loopname(chiller)} OperationScheme",
                "Condenser Loop Temperature Setpoint Node Name": f"{self.idf_get_loopname(chiller)} Supply Outlet Pipe OutletNode",
                "Maximum Loop Temperature": 50,
                "Minimum Loop Temperature":  5,
                "Maximum Loop Flow Rate":"autosize",
                "Minimum Loop Flow Rate": 0,
                "Condenser Side Inlet Node Name" : f"VSDPump_for_{self.idf_get_objname(chiller)} Water InletNode",
                "Condenser Side Outlet Node Name": f"{self.idf_get_loopname(chiller)} Supply Outlet Pipe OutletNode",
                "Condenser Side Branch List Name": self.idf_get_supplybranchlistname(chiller),
                "Condenser Side Connector List Name": f"{self.idf_get_loopname(chiller)} Supply Connectors",
                "Demand Side Inlet Node Name" : f"{self.idf_get_loopname(chiller)} Demand Inlet Pipe InletNode",
                "Demand Side Outlet Node Name": f"{self.idf_get_loopname(chiller)} Demand Outlet Pipe OutletNode",
                "Condenser Demand Side Branch List Name": self.idf_get_demandbranchlistname(chiller),
                "Condenser Demand Side Connector List Name": f"{self.idf_get_loopname(chiller)} Demand Connectors",
            }, ignore_default=False),
            IdfObject("Sizing:Plant",{
                "Plant or Condenser Loop Name": self.idf_get_loopname(chiller),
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
    
    def to_idf_main_object(self, chiller:Chiller) -> list[IdfObject]: 

        return [
            IdfObject(self.idf_objtypename, {
                "Name": self.idf_get_objname(chiller),
                "Water Inlet Node Name": f"{self.idf_get_objname(chiller)} Water InletNode",
                "Water Outlet Node Name": f"{self.idf_get_objname(chiller)} Water OutletNode",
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
    
    def to_idf_main_object(self, chiller:Chiller) -> list[IdfObject]: 

        return [
            IdfObject(self.idf_objtypename, {
                "Name": self.idf_get_objname(chiller),
                "Water Inlet Node Name": f"{self.idf_get_objname(chiller)} Water InletNode",
                "Water Outlet Node Name": f"{self.idf_get_objname(chiller)} Water OutletNode",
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
        return "FluidCooler:SingleSpeed"
    
    def to_idf_main_object(self, chiller:Chiller) -> list[IdfObject]: 

        return [
            IdfObject(self.idf_objtypename, {
                "Name": self.idf_get_objname(chiller),
                "Water Inlet Node Name": f"{self.idf_get_objname(chiller)} Water InletNode",
                "Water Outlet Node Name": f"{self.idf_get_objname(chiller)} Water OutletNode",
                "Design Air Flow Rate U-Factor Times Area Value": "autosize",
                "Nominal Capacity": self.capacity if self.capacity is not None else (chiller.capacity if chiller.capacity is not None else 1E6),
                "Design Entering Water Temperature": 35,
                "Design Entering Air Temperature"  : 28,
                "Design Entering Air WetBulb Temperature": 25.56,
                "Design Water Flow Rate"          : "autosize",
                "Design Air Flow Rate"            : "autosize",
                "Design Air Flow Rate Fan Power"  : "autosize",
            })
        ]
class ClosedTwoSpeedCoolingTower(CoolingTower):
    
    @property
    def idf_objtypename(self) -> str: 
        return "FluidCooler:TwoSpeed"
    
    def to_idf_main_object(self, chiller:Chiller) -> list[IdfObject]: 

        return [
            IdfObject(self.idf_objtypename, {
                "Name": self.idf_get_objname(chiller),
                "Water Inlet Node Name": f"{self.idf_get_objname(chiller)} Water InletNode",
                "Water Outlet Node Name": f"{self.idf_get_objname(chiller)} Water OutletNode",
                "Performance Input Method": "UFactorTimesAreaAndDesignWaterFlowRate",
                "High Fan Speed U-Factor Times Area Value": "autosize",
                "Low Fan Speed U-Factor Times Area Value": "autocalculate",
                "Design Entering Water Temperature": 35,
                "Design Entering Air Temperature"  : 28,
                "Design Entering Air Wet-Bulb Temperature": 25.56,
                "Design Water Flow Rate"          : "autosize",
                "High Fan Speed Air Flow Rate"            : "autosize",
                "High Fan Speed Fan Power"                : "autosize",
                "Low Fan Speed Air Flow Rate"            : "autocalculate",
                "Low Fan Speed Fan Power"                : "autocalculate",
            })
        ]

class AbsorptionChiller(SourceSystem):
    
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

    def to_idf_condenser_pump_control_object(self) -> list[IdfObject]:

        # EnergyPlus 26.2 ChillerGasAbsorption.cc: initialize() can request
        # design condenser flow before calculateChiller() resolves zero load.
        # Keep native flow during the first HVAC iteration, then stop the
        # dedicated pump only when both the evaporator and source loop are idle.
        name = self.idf_objname
        prefix = "AbsCondenser_" + "".join(
            character
            if character.isascii() and character.isalnum()
            else f"_{ord(character):x}_"
            for character in name
        )
        pump_name = f"VSDPump_for_{self.coolingtower.idf_get_objname(self)}"

        return [
            IdfObject("EnergyManagementSystem:Sensor", [
                f"{prefix}_Cooling", name, "Chiller Heater Evaporator Cooling Rate",
            ]),
            IdfObject("EnergyManagementSystem:Sensor", [
                f"{prefix}_Flow", f"{name} ChilledWater InletNode", "System Node Mass Flow Rate",
            ]),
            IdfObject("EnergyManagementSystem:Sensor", [
                f"{prefix}_LoopLoad", self.idf_loopname, "Plant Supply Side Cooling Demand Rate",
            ]),
            IdfObject("EnergyManagementSystem:Sensor", [
                f"{prefix}_LoopFlow", f"{self.idf_loopname} Supply Outlet Pipe OutletNode", "System Node Mass Flow Rate",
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

    def to_idf_object(self) -> list[IdfObject]:

        NONUSED_HOTWATER_FLOWRATE = 1E-4

        curve_obj = [
            IdfObject("Curve:Biquadratic", [
                f"Curve_for_{self.idf_objname}:ConstantTemperature",
                1, 0, 0, 0, 0, 0,
                0, 100, 0, 100,
                None, None, "Temperature", "Temperature", "Dimensionless",
            ]),
            IdfObject("Curve:Quadratic", [
                f"Curve_for_{self.idf_objname}:CoolingFuelPLR",
                0.03303, 0.6852, 0.2818,
                0, 1,
                None, None, "Dimensionless", "Dimensionless",
            ]),
            IdfObject("Curve:Quadratic", [
                f"Curve_for_{self.idf_objname}:ConstantPLR",
                1, 0, 0,
                0, 1,
                None, None, "Dimensionless", "Dimensionless",
            ]),
        ]

        component_obj = [
            IdfObject(self.idf_objtypename, {
                "Name": self.idf_objname,
                "Nominal Cooling Capacity": self.capacity if self.capacity is not None else "autosize",
                "Heating to Cooling Capacity Ratio": 0,
                "Fuel Input to Cooling Output Ratio": 1 / (self.cop * self.heatsource.efficiency),
                "Fuel Input to Heating Output Ratio": 1 / self.heatsource.efficiency,
                "Electric Input to Cooling Output Ratio": 0.0045,
                "Electric Input to Heating Output Ratio": 0,
                "Chilled Water Inlet Node Name": f"{self.idf_objname} ChilledWater InletNode",
                "Chilled Water Outlet Node Name": f"{self.idf_objname} ChilledWater OutletNode",
                "Condenser Inlet Node Name": f"{self.idf_objname} Condenser InletNode",
                "Condenser Outlet Node Name": f"{self.idf_objname} Condenser OutletNode",
                "Hot Water Inlet Node Name": f"{self.idf_objname} NonUsedHotWater InletNode",
                "Hot Water Outlet Node Name": f"{self.idf_objname} NonUsedHotWater OutletNode",
                "Minimum Part Load Ratio": 0.15,
                "Maximum Part Load Ratio": 1,
                "Optimum Part Load Ratio": 0.65,
                "Design Entering Condenser Water Temperature": 35,
                "Design Leaving Chilled Water Temperature": self.setpoint_temperature,
                "Design Chilled Water Flow Rate": "autosize",
                "Design Condenser Water Flow Rate": "autosize",
                "Design Hot Water Flow Rate": NONUSED_HOTWATER_FLOWRATE,
                "Cooling Capacity Function of Temperature Curve Name":
                    f"Curve_for_{self.idf_objname}:ConstantTemperature",
                "Fuel Input to Cooling Output Ratio Function of Temperature Curve Name":
                    f"Curve_for_{self.idf_objname}:ConstantTemperature",
                "Fuel Input to Cooling Output Ratio Function of Part Load Ratio Curve Name":
                    f"Curve_for_{self.idf_objname}:CoolingFuelPLR",
                "Electric Input to Cooling Output Ratio Function of Temperature Curve Name":
                    f"Curve_for_{self.idf_objname}:ConstantTemperature",
                "Electric Input to Cooling Output Ratio Function of Part Load Ratio Curve Name":
                    f"Curve_for_{self.idf_objname}:ConstantPLR",
                "Heating Capacity Function of Cooling Capacity Curve Name":
                    f"Curve_for_{self.idf_objname}:ConstantPLR",
                "Fuel Input to Heat Output Ratio During Heating Only Operation Curve Name":
                    f"Curve_for_{self.idf_objname}:ConstantPLR",
                "Temperature Curve Input Variable": "EnteringCondenser",
                "Condenser Type": "WaterCooled",
                "Chilled Water Temperature Lower Limit": 5,
                "Fuel Type": Fuel(self.heatsource.fuel).value,
            }),
            IdfObject("Pump:VariableSpeed", {
                "Name": f"VSDPump_for_{self.idf_objname}",
                "Inlet Node Name": f"VSDPump_for_{self.idf_objname} Water InletNode",
                "Outlet Node Name": f"VSDPump_for_{self.idf_objname} Water OutletNode",
                "Design Maximum Flow Rate": "autosize",
                "Motor Efficiency": self.pump_efficiency,
                "Design Power Consumption": "autosize",
            }, ignore_default=False),
        ]
        
        non_functional_pipes = [
            # supply
            IdfObject("Pipe:Adiabatic",{
                "Name": f"{self.idf_loopname} Supply Bypass Pipe",
                "Inlet Node Name": f"{self.idf_loopname} Supply Bypass Pipe InletNode",
                "Outlet Node Name": f"{self.idf_loopname} Supply Bypass Pipe OutletNode",
            }, ignore_default=False),
            IdfObject("Pipe:Adiabatic",{
                "Name": f"{self.idf_loopname} Supply Outlet Pipe",
                "Inlet Node Name": f"{self.idf_loopname} Supply Outlet Pipe InletNode",
                "Outlet Node Name": f"{self.idf_loopname} Supply Outlet Pipe OutletNode",
            }, ignore_default=False),
            # demand
            IdfObject("Pipe:Adiabatic",{
                "Name": f"{self.idf_loopname} Demand Inlet Pipe",
                "Inlet Node Name": f"{self.idf_loopname} Demand Inlet Pipe InletNode",
                "Outlet Node Name": f"{self.idf_loopname} Demand Inlet Pipe OutletNode",
            }, ignore_default=False),
            IdfObject("Pipe:Adiabatic",{
                "Name": f"{self.idf_loopname} Demand Bypass Pipe",
                "Inlet Node Name": f"{self.idf_loopname} Demand Bypass Pipe InletNode",
                "Outlet Node Name": f"{self.idf_loopname} Demand Bypass Pipe OutletNode",
            }, ignore_default=False),
            IdfObject("Pipe:Adiabatic",{
                "Name": f"{self.idf_loopname} Demand Outlet Pipe",
                "Inlet Node Name": f"{self.idf_loopname} Demand Outlet Pipe InletNode",
                "Outlet Node Name": f"{self.idf_loopname} Demand Outlet Pipe OutletNode",
            }, ignore_default=False),
        ]
        
        branches = [
            # supply
            IdfObject("Branch",{
                "Name": f"{self.idf_loopname} Supply Inlet",
                "Component 1 Object Type": "Pump:VariableSpeed",
                "Component 1 Name": f"VSDPump_for_{self.idf_objname}",
                "Component 1 Inlet Node Name" : f"VSDPump_for_{self.idf_objname} Water InletNode" ,
                "Component 1 Outlet Node Name": f"VSDPump_for_{self.idf_objname} Water OutletNode",
            }, ignore_default=False),
            IdfObject("Branch",{
                "Name": f"{self.idf_loopname} Supply Bypass",
                "Component 1 Object Type": "Pipe:Adiabatic",
                "Component 1 Name": f"{self.idf_loopname} Supply Bypass Pipe",
                "Component 1 Inlet Node Name" : f"{self.idf_loopname} Supply Bypass Pipe InletNode" ,
                "Component 1 Outlet Node Name": f"{self.idf_loopname} Supply Bypass Pipe OutletNode",
            }, ignore_default=False),
            IdfObject("Branch",{
                "Name": f"{self.idf_loopname} Supply MainComponent",
                "Component 1 Object Type": self.idf_objtypename,
                "Component 1 Name": self.idf_objname,
                "Component 1 Inlet Node Name" : f"{self.idf_objname} ChilledWater InletNode" ,
                "Component 1 Outlet Node Name": f"{self.idf_objname} ChilledWater OutletNode",
            }, ignore_default=False),
            IdfObject("Branch",{
                "Name": f"{self.idf_loopname} Supply Outlet",
                "Component 1 Object Type": "Pipe:Adiabatic",
                "Component 1 Name": f"{self.idf_loopname} Supply Outlet Pipe",
                "Component 1 Inlet Node Name" : f"{self.idf_loopname} Supply Outlet Pipe InletNode" ,
                "Component 1 Outlet Node Name": f"{self.idf_loopname} Supply Outlet Pipe OutletNode",
            }, ignore_default=False),
            # supply: list
            IdfObject("BranchList", {
               "Name": self.idf_supplybranchlistname,
               "Branch 1 Name": f"{self.idf_loopname} Supply Inlet",
               "Branch 2 Name": f"{self.idf_loopname} Supply Bypass",
               "Branch 3 Name": f"{self.idf_loopname} Supply MainComponent",
               "Branch 4 Name": f"{self.idf_loopname} Supply Outlet",
            }, ignore_default=False),
            # demand
            IdfObject("Branch",{
                "Name": f"{self.idf_loopname} Demand Inlet",
                "Component 1 Object Type": "Pipe:Adiabatic",
                "Component 1 Name": f"{self.idf_loopname} Demand Inlet Pipe",
                "Component 1 Inlet Node Name" : f"{self.idf_loopname} Demand Inlet Pipe InletNode" ,
                "Component 1 Outlet Node Name": f"{self.idf_loopname} Demand Inlet Pipe OutletNode",
            }, ignore_default=False),
            IdfObject("Branch",{
                "Name": f"{self.idf_loopname} Demand Bypass",
                "Component 1 Object Type": "Pipe:Adiabatic",
                "Component 1 Name": f"{self.idf_loopname} Demand Bypass Pipe",
                "Component 1 Inlet Node Name" : f"{self.idf_loopname} Demand Bypass Pipe InletNode" ,
                "Component 1 Outlet Node Name": f"{self.idf_loopname} Demand Bypass Pipe OutletNode",
            }, ignore_default=False),
            IdfObject("Branch",{
                "Name": f"{self.idf_loopname} Demand Outlet",
                "Component 1 Object Type": "Pipe:Adiabatic",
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
        
        connectors = [
            # supply
            IdfObject("Connector:Splitter", {
                "Name": self.idf_supplysplittername,
                "Inlet Branch Name": f"{self.idf_loopname} Supply Inlet",
                "Outlet Branch 1 Name": f"{self.idf_loopname} Supply MainComponent",
                "Outlet Branch 2 Name": f"{self.idf_loopname} Supply Bypass",
            }, ignore_default=False),
            IdfObject("Connector:Mixer", {
                "Name": self.idf_supplymixername,
                "Outlet Branch Name": f"{self.idf_loopname} Supply Outlet",
                "Inlet Branch 1 Name": f"{self.idf_loopname} Supply MainComponent",
                "Inlet Branch 2 Name": f"{self.idf_loopname} Supply Bypass",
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
        
        loop_controls = [
            # load distribution
            IdfObject("PlantEquipmentList", {
                "Name": f"{self.idf_loopname} EquipmentList",
                "Equipment 1 Object Type": self.idf_objtypename,
                "Equipment 1 Name": self.idf_objname
            }, ignore_default=False),
            IdfObject("PlantEquipmentOperation:CoolingLoad", {
                "Name": f"{self.idf_loopname} Operation",
                "Load Range 1 Lower Limit":    0,
                "Load Range 1 Upper Limit": 1E20,
                "Range 1 Equipment List Name": f"{self.idf_loopname} EquipmentList",
            }, ignore_default=False),
            IdfObject("PlantEquipmentOperationSchemes", {
                "Name": f"{self.idf_loopname} OperationScheme",
                "Control Scheme 1 Object Type": "PlantEquipmentOperation:CoolingLoad",
                "Control Scheme 1 Name": f"{self.idf_loopname} Operation",
                "Control Scheme 1 Schedule Name": "ALLON"
            }, ignore_default=False),
            # setpoint
            IdfObject("Schedule:Constant", {
                "Name": f"{self.idf_loopname} SetpointTemperature",
                "Hourly Value": self.setpoint_temperature
            }, ignore_default=False),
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
        
        # Reuse the existing loop generator, then remove the boiler component.
        nonusedsource = Boiler(
            f"NonUsedHeating_for_{self.idf_objname}",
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
                obj["Component 1 Name"] = self.idf_objname
                obj["Component 1 Inlet Node Name"] = f"{self.idf_objname} NonUsedHotWater InletNode"
                obj["Component 1 Outlet Node Name"] = f"{self.idf_objname} NonUsedHotWater OutletNode"

            elif obj.idd.name == "PlantEquipmentList":
                obj["Equipment 1 Object Type"] = self.idf_objtypename
                obj["Equipment 1 Name"] = self.idf_objname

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
        loop_controls += [
            IdfObject("SetpointManager:Scheduled", {
                "Name": f"{self.idf_objname} ChilledWater SetpointManager",
                "Control Variable": "Temperature",
                "Schedule Name": f"{self.idf_loopname} SetpointTemperature",
                "Setpoint Node or NodeList Name": f"{self.idf_objname} ChilledWater OutletNode",
            }),
            IdfObject("SetpointManager:Scheduled", {
                "Name": f"{self.idf_objname} NonUsedHotWater SetpointManager",
                "Control Variable": "Temperature",
                "Schedule Name": f"{nonusedsource.idf_loopname} SetpointTemperature",
                "Setpoint Node or NodeList Name": f"{self.idf_objname} NonUsedHotWater OutletNode",
            }),
        ]

        subloop_obj = nonusedloop_obj + self.coolingtower.to_idf_object(self)
        
        loop_obj = [
            IdfObject("PlantLoop", {
                "Name": self.idf_loopname,
                "Plant Equipment Operation Scheme Name": f"{self.idf_loopname} OperationScheme",
                "Loop Temperature Setpoint Node Name": f"{self.idf_loopname} Supply Outlet Pipe OutletNode",
                "Maximum Loop Temperature": 80,
                "Minimum Loop Temperature": 0.1,
                "Maximum Loop Flow Rate":"autosize",
                "Plant Side Inlet Node Name" : f"VSDPump_for_{self.idf_objname} Water InletNode",
                "Plant Side Outlet Node Name": f"{self.idf_loopname} Supply Outlet Pipe OutletNode",
                "Plant Side Branch List Name": self.idf_supplybranchlistname,
                "Plant Side Connector List Name": f"{self.idf_loopname} Supply Connectors",
                "Demand Side Inlet Node Name" : f"{self.idf_loopname} Demand Inlet Pipe InletNode",
                "Demand Side Outlet Node Name": f"{self.idf_loopname} Demand Outlet Pipe OutletNode",
                "Demand Side Branch List Name": self.idf_demandbranchlistname,
                "Demand Side Connector List Name": f"{self.idf_loopname} Demand Connectors",
                "Availability Manager List Name": f"{self.idf_loopname} AvailabilityManagerAssignmentList"
            }, ignore_default=False),
            IdfObject("Sizing:Plant", {
                "Plant or Condenser Loop Name": self.idf_loopname,
                "Loop Type": "Cooling",
                "Design Loop Exit Temperature": self.setpoint_temperature,
                "Loop Design Temperature Difference": 4,
            })
        ]
        
        return (curve_obj+component_obj+non_functional_pipes+branches+connectors+loop_controls+subloop_obj+loop_obj
                + self.to_idf_condenser_pump_control_object())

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
        
    def to_idf_object(self) -> list[IdfObject]:
        
        components = [
            IdfObject("Boiler:HotWater",{
                "Name": self.idf_objname,
                "Fuel Type": self.fuel.value,
                "Nominal Capacity": self.capacity if self.capacity is not None else "autosize",
                "Nominal Thermal Efficiency": self.efficiency,
                "Efficiency Curve Temperature Evaluation Variable": "LeavingBoiler",
                "Boiler Water Inlet Node Name" : f"{self.idf_objname} Water InletNode" ,
                "Boiler Water Outlet Node Name": f"{self.idf_objname} Water OutletNode",
            }, ignore_default=False),
            IdfObject("Pump:VariableSpeed",{
                "Name": f"VSDPump_for_{self.idf_objname}",
                "Inlet Node Name" : f"VSDPump_for_{self.idf_objname} Water InletNode" ,
                "Outlet Node Name": f"VSDPump_for_{self.idf_objname} Water OutletNode",
                "Design Maximum Flow Rate": "autosize",
                "Motor Efficiency": self.pump_efficiency,
                "Design Power Consumption": "autosize",
            }, ignore_default=False),
        ]
        
        non_functional_pipes = [
            # supply
            IdfObject("Pipe:Adiabatic",{
                "Name": f"{self.idf_loopname} Supply Bypass Pipe",
                "Inlet Node Name": f"{self.idf_loopname} Supply Bypass Pipe InletNode",
                "Outlet Node Name": f"{self.idf_loopname} Supply Bypass Pipe OutletNode",
            }, ignore_default=False),
            IdfObject("Pipe:Adiabatic",{
                "Name": f"{self.idf_loopname} Supply Outlet Pipe",
                "Inlet Node Name": f"{self.idf_loopname} Supply Outlet Pipe InletNode",
                "Outlet Node Name": f"{self.idf_loopname} Supply Outlet Pipe OutletNode",
            }, ignore_default=False),
            # demand
            IdfObject("Pipe:Adiabatic",{
                "Name": f"{self.idf_loopname} Demand Inlet Pipe",
                "Inlet Node Name": f"{self.idf_loopname} Demand Inlet Pipe InletNode",
                "Outlet Node Name": f"{self.idf_loopname} Demand Inlet Pipe OutletNode",
            }, ignore_default=False),
            IdfObject("Pipe:Adiabatic",{
                "Name": f"{self.idf_loopname} Demand Bypass Pipe",
                "Inlet Node Name": f"{self.idf_loopname} Demand Bypass Pipe InletNode",
                "Outlet Node Name": f"{self.idf_loopname} Demand Bypass Pipe OutletNode",
            }, ignore_default=False),
            IdfObject("Pipe:Adiabatic",{
                "Name": f"{self.idf_loopname} Demand Outlet Pipe",
                "Inlet Node Name": f"{self.idf_loopname} Demand Outlet Pipe InletNode",
                "Outlet Node Name": f"{self.idf_loopname} Demand Outlet Pipe OutletNode",
            }, ignore_default=False),
        ]
        
        branches = [
            # supply
            IdfObject("Branch",{
                "Name": f"{self.idf_loopname} Supply Inlet",
                "Component 1 Object Type": "Pump:VariableSpeed",
                "Component 1 Name": f"VSDPump_for_{self.idf_objname}",
                "Component 1 Inlet Node Name" : f"VSDPump_for_{self.idf_objname} Water InletNode" ,
                "Component 1 Outlet Node Name": f"VSDPump_for_{self.idf_objname} Water OutletNode",
            }, ignore_default=False),
            IdfObject("Branch",{
                "Name": f"{self.idf_loopname} Supply Bypass",
                "Component 1 Object Type": "Pipe:Adiabatic",
                "Component 1 Name": f"{self.idf_loopname} Supply Bypass Pipe",
                "Component 1 Inlet Node Name" : f"{self.idf_loopname} Supply Bypass Pipe InletNode" ,
                "Component 1 Outlet Node Name": f"{self.idf_loopname} Supply Bypass Pipe OutletNode",
            }, ignore_default=False),
            IdfObject("Branch",{
                "Name": f"{self.idf_loopname} Supply MainComponent",
                "Component 1 Object Type": self.idf_objtypename,
                "Component 1 Name": self.idf_objname,
                "Component 1 Inlet Node Name" : f"{self.idf_objname} Water InletNode" ,
                "Component 1 Outlet Node Name": f"{self.idf_objname} Water OutletNode",
            }, ignore_default=False),
            IdfObject("Branch",{
                "Name": f"{self.idf_loopname} Supply Outlet",
                "Component 1 Object Type": "Pipe:Adiabatic",
                "Component 1 Name": f"{self.idf_loopname} Supply Outlet Pipe",
                "Component 1 Inlet Node Name" : f"{self.idf_loopname} Supply Outlet Pipe InletNode" ,
                "Component 1 Outlet Node Name": f"{self.idf_loopname} Supply Outlet Pipe OutletNode",
            }, ignore_default=False),
            # supply: list
            IdfObject("BranchList", {
               "Name": self.idf_supplybranchlistname,
               "Branch 1 Name": f"{self.idf_loopname} Supply Inlet",
               "Branch 2 Name": f"{self.idf_loopname} Supply Bypass",
               "Branch 3 Name": f"{self.idf_loopname} Supply MainComponent",
               "Branch 4 Name": f"{self.idf_loopname} Supply Outlet",
            }, ignore_default=False),
            # demand
            IdfObject("Branch",{
                "Name": f"{self.idf_loopname} Demand Inlet",
                "Component 1 Object Type": "Pipe:Adiabatic",
                "Component 1 Name": f"{self.idf_loopname} Demand Inlet Pipe",
                "Component 1 Inlet Node Name" : f"{self.idf_loopname} Demand Inlet Pipe InletNode" ,
                "Component 1 Outlet Node Name": f"{self.idf_loopname} Demand Inlet Pipe OutletNode",
            }, ignore_default=False),
            IdfObject("Branch",{
                "Name": f"{self.idf_loopname} Demand Bypass",
                "Component 1 Object Type": "Pipe:Adiabatic",
                "Component 1 Name": f"{self.idf_loopname} Demand Bypass Pipe",
                "Component 1 Inlet Node Name" : f"{self.idf_loopname} Demand Bypass Pipe InletNode" ,
                "Component 1 Outlet Node Name": f"{self.idf_loopname} Demand Bypass Pipe OutletNode",
            }, ignore_default=False),
            IdfObject("Branch",{
                "Name": f"{self.idf_loopname} Demand Outlet",
                "Component 1 Object Type": "Pipe:Adiabatic",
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
        
        connectors = [
            # supply
            IdfObject("Connector:Splitter", {
                "Name": self.idf_supplysplittername,
                "Inlet Branch Name": f"{self.idf_loopname} Supply Inlet",
                "Outlet Branch 1 Name": f"{self.idf_loopname} Supply MainComponent",
                "Outlet Branch 2 Name": f"{self.idf_loopname} Supply Bypass",
            }, ignore_default=False),
            IdfObject("Connector:Mixer", {
                "Name": self.idf_supplymixername,
                "Outlet Branch Name": f"{self.idf_loopname} Supply Outlet",
                "Inlet Branch 1 Name": f"{self.idf_loopname} Supply MainComponent",
                "Inlet Branch 2 Name": f"{self.idf_loopname} Supply Bypass",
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
        
        loop_controls = [
            # load distribution
            IdfObject("PlantEquipmentList", {
                "Name": f"{self.idf_loopname} EquipmentList",
                "Equipment 1 Object Type": self.idf_objtypename,
                "Equipment 1 Name": self.idf_objname
            }, ignore_default=False),
            IdfObject("PlantEquipmentOperation:HeatingLoad", {
                "Name": f"{self.idf_loopname} Operation",
                "Load Range 1 Lower Limit":    0,
                "Load Range 1 Upper Limit": 1E20,
                "Range 1 Equipment List Name": f"{self.idf_loopname} EquipmentList",
            }, ignore_default=False),
            IdfObject("PlantEquipmentOperationSchemes", {
                "Name": f"{self.idf_loopname} OperationScheme",
                "Control Scheme 1 Object Type": "PlantEquipmentOperation:HeatingLoad",
                "Control Scheme 1 Name": f"{self.idf_loopname} Operation",
                "Control Scheme 1 Schedule Name": "ALLON"
            }, ignore_default=False),
            # setpoint
            IdfObject("Schedule:Constant", {
                "Name": f"{self.idf_loopname} SetpointTemperature",
                "Hourly Value": self.setpoint_temperature
            }, ignore_default=False),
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
        
        loop = [
            IdfObject("PlantLoop", {
                "Name": self.idf_loopname,
                "Plant Equipment Operation Scheme Name": f"{self.idf_loopname} OperationScheme",
                "Loop Temperature Setpoint Node Name": f"{self.idf_loopname} Supply Outlet Pipe OutletNode",
                "Maximum Loop Temperature": 99.9,
                "Minimum Loop Temperature":  0.1,
                "Maximum Loop Flow Rate":"autosize",
                "Plant Side Inlet Node Name" : f"VSDPump_for_{self.idf_objname} Water InletNode",
                "Plant Side Outlet Node Name": f"{self.idf_loopname} Supply Outlet Pipe OutletNode",
                "Plant Side Branch List Name": self.idf_supplybranchlistname,
                "Plant Side Connector List Name": f"{self.idf_loopname} Supply Connectors",
                "Demand Side Inlet Node Name" : f"{self.idf_loopname} Demand Inlet Pipe InletNode",
                "Demand Side Outlet Node Name": f"{self.idf_loopname} Demand Outlet Pipe OutletNode",
                "Demand Side Branch List Name": self.idf_demandbranchlistname,
                "Demand Side Connector List Name": f"{self.idf_loopname} Demand Connectors",
                "Availability Manager List Name": f"{self.idf_loopname} AvailabilityManagerAssignmentList"
            }, ignore_default=False),
            IdfObject("Sizing:Plant",{
                "Plant or Condenser Loop Name": self.idf_loopname,
                "Loop Type": "Heating",
                "Design Loop Exit Temperature": self.setpoint_temperature,
                "Loop Design Temperature Difference": 10,
            })
        ]
        
        return components + non_functional_pipes + branches + connectors + loop_controls + loop

    def to_idf_object_as_generator(self, target:AbsorptionChiller):
        
        subloop_obj = self.to_idf_object()
        
        generatorbranch_name = f"{self.idf_loopname} Demand MainGenerator"
        generatorbranch_obj = [
            IdfObject("Branch", {
                    "Name": generatorbranch_name,
                    "Component 1 Object Type": "Chiller:Absorption",
                    "Component 1 Name": target.idf_objname,
                    "Component 1 Inlet Node Name" : f"{target.idf_objname} Generator InletNode",
                    "Component 1 Outlet Node Name": f"{target.idf_objname} Generator OutletNode",
                }),
        ]
        
         # splitter
        subloop_demandspliter_obj = [obj for obj in subloop_obj if (obj.idd.name == "Connector:Splitter") and obj["Name"] == self.idf_demandsplittername][0]
        num_current_branches = DemandBranchAppender.count_current_branches_connector(subloop_demandspliter_obj)
        subloop_demandspliter_obj[f"Outlet Branch {num_current_branches+1} Name"] = generatorbranch_name
        
        # mixer
        subloop_demandmixer_obj = [obj for obj in subloop_obj if (obj.idd.name == "Connector:Mixer") and obj["Name"] == self.idf_demandmixername][0]
        num_current_branches = DemandBranchAppender.count_current_branches_connector(subloop_demandmixer_obj)
        subloop_demandmixer_obj[f"Inlet Branch {num_current_branches+1} Name"] = generatorbranch_name
        
        # branchlist
        subloop_demandbranchlist_obj = [obj for obj in subloop_obj if (obj.idd.name == "BranchList") and obj["Name"] == self.idf_demandbranchlistname][0]
        num_current_branches = DemandBranchAppender.count_current_branches_branchlist(subloop_demandbranchlist_obj)
        lastbranch = subloop_demandbranchlist_obj[f"Branch {num_current_branches} Name"]
        subloop_demandbranchlist_obj[f"Branch {num_current_branches} Name"] = generatorbranch_name
        subloop_demandbranchlist_obj[f"Branch {num_current_branches+1} Name"] = lastbranch
        
        return subloop_obj + generatorbranch_obj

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
        
    def to_idf_object(self) -> list[IdfObject]:
        
        components = [
            IdfObject("Boiler:Steam",{
                "Name": self.idf_objname,
                "Fuel Type": self.fuel.value,
                "Nominal Capacity": self.capacity if self.capacity is not None else "autosize",
                "Maximum Operating Pressure": self.maximum_operating_pressure,
                "Theoretical Efficiency": self.efficiency,
                "Design Outlet Steam Temperature": self.setpoint_temperature,
                "Minimum Part Load Ratio": 0.001,
                "Maximum Part Load Ratio": 1.0,
                "Optimum Part Load Ratio": 1.0,
                "Coefficient 1 of Fuel Use Function of Part Load Ratio Curve": 1.0,
                "Coefficient 2 of Fuel Use Function of Part Load Ratio Curve": 0.0,
                "Coefficient 3 of Fuel Use Function of Part Load Ratio Curve": 0.0,
                "Water Inlet Node Name"  : f"{self.idf_objname} Steam InletNode" ,
                "Steam Outlet Node Name": f"{self.idf_objname} Steam OutletNode",
            }, ignore_default=False),
            IdfObject("Pump:VariableSpeed:Condensate",{
                "Name": f"VSDPump_for_{self.idf_objname}",
                "Inlet Node Name" : f"VSDPump_for_{self.idf_objname} Steam InletNode" ,
                "Outlet Node Name": f"VSDPump_for_{self.idf_objname} Steam OutletNode",
                "Design Steam Volume Flow Rate": "autosize",
                "Motor Efficiency": self.pump_efficiency,
                "Design Power Consumption": "autosize",
            }, ignore_default=False),
        ]
        
        non_functional_pipes = [
            # supply
            IdfObject("Pipe:Adiabatic:Steam",{
                "Name": f"{self.idf_loopname} Supply Bypass Pipe",
                "Inlet Node Name": f"{self.idf_loopname} Supply Bypass Pipe InletNode",
                "Outlet Node Name": f"{self.idf_loopname} Supply Bypass Pipe OutletNode",
            }, ignore_default=False),
            IdfObject("Pipe:Adiabatic:Steam",{
                "Name": f"{self.idf_loopname} Supply Outlet Pipe",
                "Inlet Node Name": f"{self.idf_loopname} Supply Outlet Pipe InletNode",
                "Outlet Node Name": f"{self.idf_loopname} Supply Outlet Pipe OutletNode",
            }, ignore_default=False),
            # demand
            IdfObject("Pipe:Adiabatic:Steam",{
                "Name": f"{self.idf_loopname} Demand Inlet Pipe",
                "Inlet Node Name": f"{self.idf_loopname} Demand Inlet Pipe InletNode",
                "Outlet Node Name": f"{self.idf_loopname} Demand Inlet Pipe OutletNode",
            }, ignore_default=False),
            IdfObject("Pipe:Adiabatic:Steam",{
                "Name": f"{self.idf_loopname} Demand Bypass Pipe",
                "Inlet Node Name": f"{self.idf_loopname} Demand Bypass Pipe InletNode",
                "Outlet Node Name": f"{self.idf_loopname} Demand Bypass Pipe OutletNode",
            }, ignore_default=False),
            IdfObject("Pipe:Adiabatic:Steam",{
                "Name": f"{self.idf_loopname} Demand Outlet Pipe",
                "Inlet Node Name": f"{self.idf_loopname} Demand Outlet Pipe InletNode",
                "Outlet Node Name": f"{self.idf_loopname} Demand Outlet Pipe OutletNode",
            }, ignore_default=False),
        ]
        
        branches = [
            # supply
            IdfObject("Branch",{
                "Name": f"{self.idf_loopname} Supply Inlet",
                "Component 1 Object Type": "Pump:VariableSpeed:Condensate",
                "Component 1 Name": f"VSDPump_for_{self.idf_objname}",
                "Component 1 Inlet Node Name" : f"VSDPump_for_{self.idf_objname} Steam InletNode" ,
                "Component 1 Outlet Node Name": f"VSDPump_for_{self.idf_objname} Steam OutletNode",
            }, ignore_default=False),
            IdfObject("Branch",{
                "Name": f"{self.idf_loopname} Supply Bypass",
                "Component 1 Object Type": "Pipe:Adiabatic:Steam",
                "Component 1 Name": f"{self.idf_loopname} Supply Bypass Pipe",
                "Component 1 Inlet Node Name" : f"{self.idf_loopname} Supply Bypass Pipe InletNode" ,
                "Component 1 Outlet Node Name": f"{self.idf_loopname} Supply Bypass Pipe OutletNode",
            }, ignore_default=False),
            IdfObject("Branch",{
                "Name": f"{self.idf_loopname} Supply MainComponent",
                "Component 1 Object Type": self.idf_objtypename,
                "Component 1 Name": self.idf_objname,
                "Component 1 Inlet Node Name" : f"{self.idf_objname} Steam InletNode" ,
                "Component 1 Outlet Node Name": f"{self.idf_objname} Steam OutletNode",
            }, ignore_default=False),
            IdfObject("Branch",{
                "Name": f"{self.idf_loopname} Supply Outlet",
                "Component 1 Object Type": "Pipe:Adiabatic:Steam",
                "Component 1 Name": f"{self.idf_loopname} Supply Outlet Pipe",
                "Component 1 Inlet Node Name" : f"{self.idf_loopname} Supply Outlet Pipe InletNode" ,
                "Component 1 Outlet Node Name": f"{self.idf_loopname} Supply Outlet Pipe OutletNode",
            }, ignore_default=False),
            # supply: list
            IdfObject("BranchList", {
               "Name": self.idf_supplybranchlistname,
               "Branch 1 Name": f"{self.idf_loopname} Supply Inlet",
               "Branch 2 Name": f"{self.idf_loopname} Supply Bypass",
               "Branch 3 Name": f"{self.idf_loopname} Supply MainComponent",
               "Branch 4 Name": f"{self.idf_loopname} Supply Outlet",
            }, ignore_default=False),
            # demand
            IdfObject("Branch",{
                "Name": f"{self.idf_loopname} Demand Inlet",
                "Component 1 Object Type": "Pipe:Adiabatic:Steam",
                "Component 1 Name": f"{self.idf_loopname} Demand Inlet Pipe",
                "Component 1 Inlet Node Name" : f"{self.idf_loopname} Demand Inlet Pipe InletNode" ,
                "Component 1 Outlet Node Name": f"{self.idf_loopname} Demand Inlet Pipe OutletNode",
            }, ignore_default=False),
            IdfObject("Branch",{
                "Name": f"{self.idf_loopname} Demand Bypass",
                "Component 1 Object Type": "Pipe:Adiabatic:Steam",
                "Component 1 Name": f"{self.idf_loopname} Demand Bypass Pipe",
                "Component 1 Inlet Node Name" : f"{self.idf_loopname} Demand Bypass Pipe InletNode" ,
                "Component 1 Outlet Node Name": f"{self.idf_loopname} Demand Bypass Pipe OutletNode",
            }, ignore_default=False),
            IdfObject("Branch",{
                "Name": f"{self.idf_loopname} Demand Outlet",
                "Component 1 Object Type": "Pipe:Adiabatic:Steam",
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
        
        connectors = [
            # supply
            IdfObject("Connector:Splitter", {
                "Name": self.idf_supplysplittername,
                "Inlet Branch Name": f"{self.idf_loopname} Supply Inlet",
                "Outlet Branch 1 Name": f"{self.idf_loopname} Supply MainComponent",
                "Outlet Branch 2 Name": f"{self.idf_loopname} Supply Bypass",
            }, ignore_default=False),
            IdfObject("Connector:Mixer", {
                "Name": self.idf_supplymixername,
                "Outlet Branch Name": f"{self.idf_loopname} Supply Outlet",
                "Inlet Branch 1 Name": f"{self.idf_loopname} Supply MainComponent",
                "Inlet Branch 2 Name": f"{self.idf_loopname} Supply Bypass",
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
        
        loop_controls = [
            # load distribution
            IdfObject("PlantEquipmentList", {
                "Name": f"{self.idf_loopname} EquipmentList",
                "Equipment 1 Object Type": self.idf_objtypename,
                "Equipment 1 Name": self.idf_objname
            }, ignore_default=False),
            IdfObject("PlantEquipmentOperation:HeatingLoad", {
                "Name": f"{self.idf_loopname} Operation",
                "Load Range 1 Lower Limit":    0,
                "Load Range 1 Upper Limit": 1E20,
                "Range 1 Equipment List Name": f"{self.idf_loopname} EquipmentList",
            }, ignore_default=False),
            IdfObject("PlantEquipmentOperationSchemes", {
                "Name": f"{self.idf_loopname} OperationScheme",
                "Control Scheme 1 Object Type": "PlantEquipmentOperation:HeatingLoad",
                "Control Scheme 1 Name": f"{self.idf_loopname} Operation",
                "Control Scheme 1 Schedule Name": "ALLON"
            }, ignore_default=False),
            # setpoint
            IdfObject("Schedule:Constant", {
                "Name": f"{self.idf_loopname} SetpointTemperature",
                "Hourly Value": self.setpoint_temperature
            }, ignore_default=False),
            IdfObject("SetpointManager:Scheduled", {
                "Name":  f"{self.idf_loopname} SetpointManager",
                "Control Variable": "Temperature",
                "Schedule Name": f"{self.idf_loopname} SetpointTemperature",
                "Setpoint Node or NodeList Name": f"{self.idf_loopname} Supply Outlet Pipe OutletNode",
            }, ignore_default=False),
            IdfObject("SetpointManager:Scheduled", {
                "Name": f"{self.idf_objname} SetpointManager",
                "Control Variable": "Temperature",
                "Schedule Name": f"{self.idf_loopname} SetpointTemperature",
                "Setpoint Node or NodeList Name": f"{self.idf_objname} Steam OutletNode",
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
        
        loop = [
            IdfObject("PlantLoop", {
                "Name": self.idf_loopname,
                "Fluid Type": "Steam",
                "Plant Equipment Operation Scheme Name": f"{self.idf_loopname} OperationScheme",
                "Loop Temperature Setpoint Node Name": f"{self.idf_loopname} Supply Outlet Pipe OutletNode",
                "Maximum Loop Temperature": self.setpoint_temperature + 10,
                "Minimum Loop Temperature":  0.1,
                "Maximum Loop Flow Rate":"autosize",
                "Plant Side Inlet Node Name" : f"VSDPump_for_{self.idf_objname} Steam InletNode",
                "Plant Side Outlet Node Name": f"{self.idf_loopname} Supply Outlet Pipe OutletNode",
                "Plant Side Branch List Name": self.idf_supplybranchlistname,
                "Plant Side Connector List Name": f"{self.idf_loopname} Supply Connectors",
                "Demand Side Inlet Node Name" : f"{self.idf_loopname} Demand Inlet Pipe InletNode",
                "Demand Side Outlet Node Name": f"{self.idf_loopname} Demand Outlet Pipe OutletNode",
                "Demand Side Branch List Name": self.idf_demandbranchlistname,
                "Demand Side Connector List Name": f"{self.idf_loopname} Demand Connectors",
                "Availability Manager List Name": f"{self.idf_loopname} AvailabilityManagerAssignmentList",
                "Plant Loop Demand Calculation Scheme": "SingleSetpoint",
            }, ignore_default=False),
            IdfObject("Sizing:Plant",{
                "Plant or Condenser Loop Name": self.idf_loopname,
                "Loop Type": "Steam",
                "Design Loop Exit Temperature": self.setpoint_temperature,
                "Loop Design Temperature Difference": self.degree_of_subcooling,
            })
        ]
        
        return components + non_functional_pipes + branches + connectors + loop_controls + loop
    

class DistrictHeating(SourceSystem):
    
    SETPOINT_TEMPERATURE_DEFAULT = 120
    RETURN_TEMPERATURE_DEFAULT   = 65
    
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
    
    @property
    def idf_inletnodename(self) -> str:
        return f"{self.idf_objname} Supply Outlet Pipe OutletNode"
    
    @property
    def idf_outletnodename(self) -> str:
        return f"{self.idf_objname} Demand Inlet Pipe InletNode"
    
    def to_idf_object(self) -> list[IdfObject]:
        
        components = [
            IdfObject(self.idf_objtypename,{
                "Name": self.idf_objname,
                "Nominal Capacity": self.capacity if self.capacity is not None else "autosize",
                "Hot Water Inlet Node Name" : self.idf_inletnodename,
                "Hot Water Outlet Node Name": self.idf_outletnodename,
            }, ignore_default=False),
            IdfObject("Pump:VariableSpeed",{
                "Name": f"VSDPump_for_{self.idf_objname}",
                "Inlet Node Name" : f"VSDPump_for_{self.idf_objname} Water InletNode" ,
                "Outlet Node Name": f"VSDPump_for_{self.idf_objname} Water OutletNode",
                "Design Maximum Flow Rate": "autosize",
                "Motor Efficiency": self.pump_efficiency,
                "Design Power Consumption": "autosize",
            }, ignore_default=False),
        ]
        
        non_functional_pipes = [
            # supply
            IdfObject("Pipe:Adiabatic",{
                "Name": f"{self.idf_loopname} Supply Bypass Pipe",
                "Inlet Node Name": f"{self.idf_loopname} Supply Bypass Pipe InletNode",
                "Outlet Node Name": f"{self.idf_loopname} Supply Bypass Pipe OutletNode",
            }, ignore_default=False),
            IdfObject("Pipe:Adiabatic",{
                "Name": f"{self.idf_loopname} Supply Outlet Pipe",
                "Inlet Node Name": f"{self.idf_loopname} Supply Outlet Pipe InletNode",
                "Outlet Node Name": f"{self.idf_loopname} Supply Outlet Pipe OutletNode",
            }, ignore_default=False),
            # demand
            IdfObject("Pipe:Adiabatic",{
                "Name": f"{self.idf_loopname} Demand Inlet Pipe",
                "Inlet Node Name": f"{self.idf_loopname} Demand Inlet Pipe InletNode",
                "Outlet Node Name": f"{self.idf_loopname} Demand Inlet Pipe OutletNode",
            }, ignore_default=False),
            IdfObject("Pipe:Adiabatic",{
                "Name": f"{self.idf_loopname} Demand Bypass Pipe",
                "Inlet Node Name": f"{self.idf_loopname} Demand Bypass Pipe InletNode",
                "Outlet Node Name": f"{self.idf_loopname} Demand Bypass Pipe OutletNode",
            }, ignore_default=False),
            IdfObject("Pipe:Adiabatic",{
                "Name": f"{self.idf_loopname} Demand Outlet Pipe",
                "Inlet Node Name": f"{self.idf_loopname} Demand Outlet Pipe InletNode",
                "Outlet Node Name": f"{self.idf_loopname} Demand Outlet Pipe OutletNode",
            }, ignore_default=False),
        ]
        
        branches = [
            # supply
            IdfObject("Branch",{
                "Name": f"{self.idf_loopname} Supply Inlet",
                "Component 1 Object Type": "Pump:VariableSpeed",
                "Component 1 Name": f"VSDPump_for_{self.idf_objname}",
                "Component 1 Inlet Node Name" : f"VSDPump_for_{self.idf_objname} Water InletNode" ,
                "Component 1 Outlet Node Name": f"VSDPump_for_{self.idf_objname} Water OutletNode",
            }, ignore_default=False),
            IdfObject("Branch",{
                "Name": f"{self.idf_loopname} Supply Bypass",
                "Component 1 Object Type": "Pipe:Adiabatic",
                "Component 1 Name": f"{self.idf_loopname} Supply Bypass Pipe",
                "Component 1 Inlet Node Name" : f"{self.idf_loopname} Supply Bypass Pipe InletNode" ,
                "Component 1 Outlet Node Name": f"{self.idf_loopname} Supply Bypass Pipe OutletNode",
            }, ignore_default=False),
            IdfObject("Branch",{
                "Name": f"{self.idf_loopname} Supply MainComponent",
                "Component 1 Object Type": self.idf_objtypename,
                "Component 1 Name": self.idf_objname,
                "Component 1 Inlet Node Name" : self.idf_inletnodename,
                "Component 1 Outlet Node Name": self.idf_outletnodename,
            }, ignore_default=False),
            IdfObject("Branch",{
                "Name": f"{self.idf_loopname} Supply Outlet",
                "Component 1 Object Type": "Pipe:Adiabatic",
                "Component 1 Name": f"{self.idf_loopname} Supply Outlet Pipe",
                "Component 1 Inlet Node Name" : f"{self.idf_loopname} Supply Outlet Pipe InletNode" ,
                "Component 1 Outlet Node Name": f"{self.idf_loopname} Supply Outlet Pipe OutletNode",
            }, ignore_default=False),
            # supply: list
            IdfObject("BranchList", {
               "Name": self.idf_supplybranchlistname,
               "Branch 1 Name": f"{self.idf_loopname} Supply Inlet",
               "Branch 2 Name": f"{self.idf_loopname} Supply Bypass",
               "Branch 3 Name": f"{self.idf_loopname} Supply MainComponent",
               "Branch 4 Name": f"{self.idf_loopname} Supply Outlet",
            }, ignore_default=False),
            # demand
            IdfObject("Branch",{
                "Name": f"{self.idf_loopname} Demand Inlet",
                "Component 1 Object Type": "Pipe:Adiabatic",
                "Component 1 Name": f"{self.idf_loopname} Demand Inlet Pipe",
                "Component 1 Inlet Node Name" : f"{self.idf_loopname} Demand Inlet Pipe InletNode" ,
                "Component 1 Outlet Node Name": f"{self.idf_loopname} Demand Inlet Pipe OutletNode",
            }, ignore_default=False),
            IdfObject("Branch",{
                "Name": f"{self.idf_loopname} Demand Bypass",
                "Component 1 Object Type": "Pipe:Adiabatic",
                "Component 1 Name": f"{self.idf_loopname} Demand Bypass Pipe",
                "Component 1 Inlet Node Name" : f"{self.idf_loopname} Demand Bypass Pipe InletNode" ,
                "Component 1 Outlet Node Name": f"{self.idf_loopname} Demand Bypass Pipe OutletNode",
            }, ignore_default=False),
            IdfObject("Branch",{
                "Name": f"{self.idf_loopname} Demand Outlet",
                "Component 1 Object Type": "Pipe:Adiabatic",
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
        
        connectors = [
            # supply
            IdfObject("Connector:Splitter", {
                "Name": self.idf_supplysplittername,
                "Inlet Branch Name": f"{self.idf_loopname} Supply Inlet",
                "Outlet Branch 1 Name": f"{self.idf_loopname} Supply MainComponent",
                "Outlet Branch 2 Name": f"{self.idf_loopname} Supply Bypass",
            }, ignore_default=False),
            IdfObject("Connector:Mixer", {
                "Name": self.idf_supplymixername,
                "Outlet Branch Name": f"{self.idf_loopname} Supply Outlet",
                "Inlet Branch 1 Name": f"{self.idf_loopname} Supply MainComponent",
                "Inlet Branch 2 Name": f"{self.idf_loopname} Supply Bypass",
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
        
        loop_controls = [
            # load distribution
            IdfObject("PlantEquipmentList", {
                "Name": f"{self.idf_loopname} EquipmentList",
                "Equipment 1 Object Type": self.idf_objtypename,
                "Equipment 1 Name": self.idf_objname
            }, ignore_default=False),
            IdfObject("PlantEquipmentOperation:HeatingLoad", {
                "Name": f"{self.idf_loopname} Operation",
                "Load Range 1 Lower Limit":    0,
                "Load Range 1 Upper Limit": 1E20,
                "Range 1 Equipment List Name": f"{self.idf_loopname} EquipmentList",
            }, ignore_default=False),
            IdfObject("PlantEquipmentOperationSchemes", {
                "Name": f"{self.idf_loopname} OperationScheme",
                "Control Scheme 1 Object Type": "PlantEquipmentOperation:HeatingLoad",
                "Control Scheme 1 Name": f"{self.idf_loopname} Operation",
                "Control Scheme 1 Schedule Name": "ALLON"
            }, ignore_default=False),
            # setpoint
            IdfObject("Schedule:Constant", {
                "Name": f"{self.idf_loopname} SetpointTemperature",
                "Hourly Value": DistrictHeating.SETPOINT_TEMPERATURE_DEFAULT
            }, ignore_default=False),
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
        
        loop = [
            IdfObject("PlantLoop", {
                "Name": self.idf_loopname,
                "Plant Equipment Operation Scheme Name": f"{self.idf_loopname} OperationScheme",
                "Loop Temperature Setpoint Node Name": f"{self.idf_loopname} Supply Outlet Pipe OutletNode",
                "Maximum Loop Temperature": DistrictHeating.SETPOINT_TEMPERATURE_DEFAULT + 10,
                "Minimum Loop Temperature":  0.1,
                "Maximum Loop Flow Rate":"autosize",
                "Plant Side Inlet Node Name" : f"VSDPump_for_{self.idf_objname} Water InletNode",
                "Plant Side Outlet Node Name": f"{self.idf_loopname} Supply Outlet Pipe OutletNode",
                "Plant Side Branch List Name": self.idf_supplybranchlistname,
                "Plant Side Connector List Name": f"{self.idf_loopname} Supply Connectors",
                "Demand Side Inlet Node Name" : f"{self.idf_loopname} Demand Inlet Pipe InletNode",
                "Demand Side Outlet Node Name": f"{self.idf_loopname} Demand Outlet Pipe OutletNode",
                "Demand Side Branch List Name": self.idf_demandbranchlistname,
                "Demand Side Connector List Name": f"{self.idf_loopname} Demand Connectors",
                "Availability Manager List Name": f"{self.idf_loopname} AvailabilityManagerAssignmentList"
            }, ignore_default=False),
            IdfObject("Sizing:Plant",{
                "Plant or Condenser Loop Name": self.idf_loopname,
                "Loop Type": "Heating",
                "Design Loop Exit Temperature": DistrictHeating.SETPOINT_TEMPERATURE_DEFAULT,
                "Loop Design Temperature Difference": DistrictHeating.SETPOINT_TEMPERATURE_DEFAULT - DistrictHeating.RETURN_TEMPERATURE_DEFAULT,
            })
        ]
        
        return components + non_functional_pipes + branches + connectors + loop_controls + loop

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
    
    @property
    def idf_inletnodename(self) -> str:
        return f"{self.idf_objname} Supply Outlet Pipe OutletNode"
    
    @property
    def idf_outletnodename(self) -> str:
        return f"{self.idf_objname} Demand Inlet Pipe InletNode"
    
    def to_idf_object(self) -> list[IdfObject]:
        
        component_obj = [
            IdfObject(self.idf_objtypename,{
                "Name": self.idf_objname,
                "Nominal Capacity": self.capacity if self.capacity is not None else "autosize",
                "Chilled Water Inlet Node Name" : self.idf_inletnodename,
                "Chilled Water Outlet Node Name": self.idf_outletnodename,
            }, ignore_default=False),
            IdfObject("Pump:VariableSpeed",{
                "Name": f"VSDPump_for_{self.idf_objname}",
                "Inlet Node Name" : f"VSDPump_for_{self.idf_objname} Water InletNode" ,
                "Outlet Node Name": f"VSDPump_for_{self.idf_objname} Water OutletNode",
                "Design Maximum Flow Rate": "autosize",
                "Motor Efficiency": self.pump_efficiency,
                "Design Power Consumption": "autosize",
            }, ignore_default=False),
        ]
        
        non_functional_pipes = [
            # supply
            IdfObject("Pipe:Adiabatic",{
                "Name": f"{self.idf_loopname} Supply Bypass Pipe",
                "Inlet Node Name": f"{self.idf_loopname} Supply Bypass Pipe InletNode",
                "Outlet Node Name": f"{self.idf_loopname} Supply Bypass Pipe OutletNode",
            }, ignore_default=False),
            IdfObject("Pipe:Adiabatic",{
                "Name": f"{self.idf_loopname} Supply Outlet Pipe",
                "Inlet Node Name": f"{self.idf_loopname} Supply Outlet Pipe InletNode",
                "Outlet Node Name": f"{self.idf_loopname} Supply Outlet Pipe OutletNode",
            }, ignore_default=False),
            # demand
            IdfObject("Pipe:Adiabatic",{
                "Name": f"{self.idf_loopname} Demand Inlet Pipe",
                "Inlet Node Name": f"{self.idf_loopname} Demand Inlet Pipe InletNode",
                "Outlet Node Name": f"{self.idf_loopname} Demand Inlet Pipe OutletNode",
            }, ignore_default=False),
            IdfObject("Pipe:Adiabatic",{
                "Name": f"{self.idf_loopname} Demand Bypass Pipe",
                "Inlet Node Name": f"{self.idf_loopname} Demand Bypass Pipe InletNode",
                "Outlet Node Name": f"{self.idf_loopname} Demand Bypass Pipe OutletNode",
            }, ignore_default=False),
            IdfObject("Pipe:Adiabatic",{
                "Name": f"{self.idf_loopname} Demand Outlet Pipe",
                "Inlet Node Name": f"{self.idf_loopname} Demand Outlet Pipe InletNode",
                "Outlet Node Name": f"{self.idf_loopname} Demand Outlet Pipe OutletNode",
            }, ignore_default=False),
        ]
        
        branches = [
            # supply
            IdfObject("Branch",{
                "Name": f"{self.idf_loopname} Supply Inlet",
                "Component 1 Object Type": "Pump:VariableSpeed",
                "Component 1 Name": f"VSDPump_for_{self.idf_objname}",
                "Component 1 Inlet Node Name" : f"VSDPump_for_{self.idf_objname} Water InletNode" ,
                "Component 1 Outlet Node Name": f"VSDPump_for_{self.idf_objname} Water OutletNode",
            }, ignore_default=False),
            IdfObject("Branch",{
                "Name": f"{self.idf_loopname} Supply Bypass",
                "Component 1 Object Type": "Pipe:Adiabatic",
                "Component 1 Name": f"{self.idf_loopname} Supply Bypass Pipe",
                "Component 1 Inlet Node Name" : f"{self.idf_loopname} Supply Bypass Pipe InletNode" ,
                "Component 1 Outlet Node Name": f"{self.idf_loopname} Supply Bypass Pipe OutletNode",
            }, ignore_default=False),
            IdfObject("Branch",{
                "Name": f"{self.idf_loopname} Supply MainComponent",
                "Component 1 Object Type": self.idf_objtypename,
                "Component 1 Name": self.idf_objname,
                "Component 1 Inlet Node Name" : self.idf_inletnodename,
                "Component 1 Outlet Node Name": self.idf_outletnodename,
            }, ignore_default=False),
            IdfObject("Branch",{
                "Name": f"{self.idf_loopname} Supply Outlet",
                "Component 1 Object Type": "Pipe:Adiabatic",
                "Component 1 Name": f"{self.idf_loopname} Supply Outlet Pipe",
                "Component 1 Inlet Node Name" : f"{self.idf_loopname} Supply Outlet Pipe InletNode" ,
                "Component 1 Outlet Node Name": f"{self.idf_loopname} Supply Outlet Pipe OutletNode",
            }, ignore_default=False),
            # supply: list
            IdfObject("BranchList", {
               "Name": self.idf_supplybranchlistname,
               "Branch 1 Name": f"{self.idf_loopname} Supply Inlet",
               "Branch 2 Name": f"{self.idf_loopname} Supply Bypass",
               "Branch 3 Name": f"{self.idf_loopname} Supply MainComponent",
               "Branch 4 Name": f"{self.idf_loopname} Supply Outlet",
            }, ignore_default=False),
            # demand
            IdfObject("Branch",{
                "Name": f"{self.idf_loopname} Demand Inlet",
                "Component 1 Object Type": "Pipe:Adiabatic",
                "Component 1 Name": f"{self.idf_loopname} Demand Inlet Pipe",
                "Component 1 Inlet Node Name" : f"{self.idf_loopname} Demand Inlet Pipe InletNode" ,
                "Component 1 Outlet Node Name": f"{self.idf_loopname} Demand Inlet Pipe OutletNode",
            }, ignore_default=False),
            IdfObject("Branch",{
                "Name": f"{self.idf_loopname} Demand Bypass",
                "Component 1 Object Type": "Pipe:Adiabatic",
                "Component 1 Name": f"{self.idf_loopname} Demand Bypass Pipe",
                "Component 1 Inlet Node Name" : f"{self.idf_loopname} Demand Bypass Pipe InletNode" ,
                "Component 1 Outlet Node Name": f"{self.idf_loopname} Demand Bypass Pipe OutletNode",
            }, ignore_default=False),
            IdfObject("Branch",{
                "Name": f"{self.idf_loopname} Demand Outlet",
                "Component 1 Object Type": "Pipe:Adiabatic",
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
        
        connectors = [
            # supply
            IdfObject("Connector:Splitter", {
                "Name": self.idf_supplysplittername,
                "Inlet Branch Name": f"{self.idf_loopname} Supply Inlet",
                "Outlet Branch 1 Name": f"{self.idf_loopname} Supply MainComponent",
                "Outlet Branch 2 Name": f"{self.idf_loopname} Supply Bypass",
            }, ignore_default=False),
            IdfObject("Connector:Mixer", {
                "Name": self.idf_supplymixername,
                "Outlet Branch Name": f"{self.idf_loopname} Supply Outlet",
                "Inlet Branch 1 Name": f"{self.idf_loopname} Supply MainComponent",
                "Inlet Branch 2 Name": f"{self.idf_loopname} Supply Bypass",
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
        
        loop_controls = [
            # load distribution
            IdfObject("PlantEquipmentList", {
                "Name": f"{self.idf_loopname} EquipmentList",
                "Equipment 1 Object Type": self.idf_objtypename,
                "Equipment 1 Name": self.idf_objname
            }, ignore_default=False),
            IdfObject("PlantEquipmentOperation:CoolingLoad", {
                "Name": f"{self.idf_loopname} Operation",
                "Load Range 1 Lower Limit":    0,
                "Load Range 1 Upper Limit": 1E20,
                "Range 1 Equipment List Name": f"{self.idf_loopname} EquipmentList",
            }, ignore_default=False),
            IdfObject("PlantEquipmentOperationSchemes", {
                "Name": f"{self.idf_loopname} OperationScheme",
                "Control Scheme 1 Object Type": "PlantEquipmentOperation:CoolingLoad",
                "Control Scheme 1 Name": f"{self.idf_loopname} Operation",
                "Control Scheme 1 Schedule Name": "ALLON"
            }, ignore_default=False),
            # setpoint
            IdfObject("Schedule:Constant", {
                "Name": f"{self.idf_loopname} SetpointTemperature",
                "Hourly Value": DistrictCooling.SETPOINT_TEMPERATURE_DEFAULT
            }, ignore_default=False),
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
        
        loop = [
            IdfObject("PlantLoop", {
                "Name": self.idf_loopname,
                "Plant Equipment Operation Scheme Name": f"{self.idf_loopname} OperationScheme",
                "Loop Temperature Setpoint Node Name": f"{self.idf_loopname} Supply Outlet Pipe OutletNode",
                "Maximum Loop Temperature": 80,
                "Minimum Loop Temperature": 0.1,
                "Maximum Loop Flow Rate":"autosize",
                "Plant Side Inlet Node Name" : f"VSDPump_for_{self.idf_objname} Water InletNode",
                "Plant Side Outlet Node Name": f"{self.idf_loopname} Supply Outlet Pipe OutletNode",
                "Plant Side Branch List Name": self.idf_supplybranchlistname,
                "Plant Side Connector List Name": f"{self.idf_loopname} Supply Connectors",
                "Demand Side Inlet Node Name" : f"{self.idf_loopname} Demand Inlet Pipe InletNode",
                "Demand Side Outlet Node Name": f"{self.idf_loopname} Demand Outlet Pipe OutletNode",
                "Demand Side Branch List Name": self.idf_demandbranchlistname,
                "Demand Side Connector List Name": f"{self.idf_loopname} Demand Connectors",
                "Availability Manager List Name": f"{self.idf_loopname} AvailabilityManagerAssignmentList"
            }, ignore_default=False),
            IdfObject("Sizing:Plant",{
                "Plant or Condenser Loop Name": self.idf_loopname,
                "Loop Type": "Cooling",
                "Design Loop Exit Temperature": DistrictCooling.SETPOINT_TEMPERATURE_DEFAULT,
                "Loop Design Temperature Difference": 4,
            })
        ]
        
        return component_obj + non_functional_pipes + branches + connectors + loop_controls + loop

# ---------------------------------------------------------------------------- #
#                                SUPPLY SYSTEMS                                #
# ---------------------------------------------------------------------------- #


class SupplySystemToIdfPostProcessor(ABC):
    
    @final
    def __init__(self,
        supply:SupplySystem,
        zone  :Zone        ,
        ) -> None:
        
        self.zone   = zone
        self.supply = supply
    
    @property
    def source(self) -> SourceSystem:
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
    
    def append_to_spliter(self, idf:IDF) -> None:
        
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
        self.append_to_spliter(idf)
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

        return schedule.changetype(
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
        
        target_adjacent_construction_names = [
            f"{surf.adjacent.construction.name}:for:{surf.adjacent.name}"
            for surf in target_surfaces
            if surf.adjacent is not None
        ]
        
        for idfobj in idf["Construction"]:
            
            if idfobj["Name"] in target_construction_names:
                
                cur_layers = len([field for field in idfobj.values() if field is not None]) -1
                idfobj[cur_layers+1] = self.supply.idf_get_lowerlayername(self.zone)
                idfobj[cur_layers+2] = self.supply.idf_get_upperlayername(self.zone)
                
            if idfobj["Name"] in target_adjacent_construction_names:
                            
                cur_layers = len([field for field in idfobj.values() if field is not None]) -1
                for n, material_name in zip(range(3, 3+cur_layers), [
                    field for field
                    in list(idfobj.values())[1:]
                    if field is not None
                ]):
                    idfobj[n] = material_name
                idfobj[1] = self.supply.idf_get_upperlayername(self.zone)
                idfobj[2] = self.supply.idf_get_lowerlayername(self.zone)
    
        return

class SupplySystem(ABC):
    
    @abstractmethod
    def to_idf_object(self,
        zone       :Zone,
        for_heating:bool,
        for_cooling:bool,
        ) -> list[IdfObject]: ...
    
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
    def sources(
        self,
        ) -> tuple[SourceSystem, ...]:

        unique_sources = []

        for system in self.systems:
            source = system.source

            if source is None:
                continue

            if not any(source is existing for existing in unique_sources):
                unique_sources.append(source)

        return tuple(unique_sources)
    
    def to_idf_object(
        self,
        zone: Zone,
        ) -> tuple[list[IdfObject],list[SupplySystemToIdfPostProcessor]]:

        idf_objects = []
        postprocessors = []

        for system, availability in zip(
            self.systems,
            self.availabilities,
           ):
            objects, processors = (
                system.to_idf_object(
                    zone,
                    for_heating=system.heatable,
                    for_cooling=system.coolable,
                    availability=availability,
                )
            )

            idf_objects.extend(objects)
            postprocessors.extend(processors)

            if availability is not None:
                idf_objects.append(
                    availability.to_idf_object()
                )

        postprocessors.append(
            SequentialLoadFractionController(
                self,
                zone,
            )
        )

        return idf_objects, postprocessors    
        
    
class DXIndoorUnit(SupplySystem):
    
    def __init__(self,
        name,
        source:SourceSystem,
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
        return True
        
    @property
    def coolable(self) -> bool:
        return True
    
    """ idf-related
    """
    
    @property
    def idf_objtypename(self) -> str:
        return "ZoneHVAC:TerminalUnit:VariableRefrigerantFlow"
    
    def to_idf_object(self,
        zone       :Zone,
        for_heating:bool,
        for_cooling:bool,
        availability:None|Schedule=None,
        ) -> tuple[list[IdfObject], list[SupplySystemToIdfPostProcessor]]:
        
        if availability is None:
            availability = zone.profile.hvac_availability
        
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
                "Rated Air Flow Rate": 0.01*zone.floor_area,
                "Coil Air Inlet Node": self.idf_get_airinletnodename(zone),
                "Coil Air Outlet Node": f"{self.idf_get_objname(zone)} CoolingCoil2HeatingCoil Air MiddleNode",
                "Cooling Capacity Ratio Modifier Function of Temperature Curve Name": f"Curve_for_{self.idf_get_objname(zone)}:CoolingCapaTemp",
                "Cooling Capacity Modifier Curve Function of Flow Fraction Name": f"Curve_for_{self.idf_get_objname(zone)}:CoolingCapaFlow",            
            }),
            IdfObject("Coil:Heating:DX:VariableRefrigerantFlow", {
                "Name": f"HeatingCoil_for_{self.idf_get_objname(zone)}",
                "Availability Schedule": availability.name if for_heating else "ALLOFF",
                "Gross Rated Heating Capacity": "autosize" if for_heating else 0.1,
                "Rated Air Flow Rate": 0.01*zone.floor_area,
                "Coil Air Inlet Node": f"{self.idf_get_objname(zone)} CoolingCoil2HeatingCoil Air MiddleNode",
                "Coil Air Outlet Node": f"{self.idf_get_objname(zone)} HeatingCoil2Fan Air MiddleNode",
                "Heating Capacity Ratio Modifier Function of Temperature Curve Name": f"Curve_for_{self.idf_get_objname(zone)}:HeatingCapaTemp",
                "Heating Capacity Modifier Function of Flow Fraction Curve Name": f"Curve_for_{self.idf_get_objname(zone)}:HeatingCapaFlow",
            }),
            IdfObject("Fan:ConstantVolume", {
                "Name": f"Fan_for_{self.idf_get_objname(zone)}",
                "Availability Schedule Name": availability.name,
                "Fan Total Efficiency": self.fan_efficiency,
                "Pressure Rise": self.fan_pressure,
                "Maximum Flow Rate": 0.01*zone.floor_area,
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
                "Cooling Supply Air Flow Rate"   : "autosize",
                "No Cooling Supply Air Flow Rate": "autosize",
                "Heating Supply Air Flow Rate"   : "autosize",
                "No Heating Supply Air Flow Rate": "autosize",
                "Cooling Outdoor Air Flow Rate": 0,
                "Heating Outdoor Air Flow Rate": 0,
                "No Load Outdoor Air Flow Rate": 0,
                "Supply Air Fan Operating Mode Schedule Name": "ALLON",
                "Supply Air Fan Placement": "DrawThrough",
                "Supply Air Fan Object Name": f"Fan_for_{self.idf_get_objname(zone)}",
                "Cooling Coil Object Type": "Coil:Cooling:DX:VariableRefrigerantFlow",
                "Cooling Coil Object Name": f"CoolingCoil_for_{self.idf_get_objname(zone)}",
                "Heating Coil Object Type": "Coil:Heating:DX:VariableRefrigerantFlow",
                "Heating Coil Object Name": f"HeatingCoil_for_{self.idf_get_objname(zone)}",
            })
        ]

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
        source:SourceSystem,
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
        return isinstance(self.source, Boiler|DistrictHeating)
        
    @property
    def coolable(self) -> bool:
        return isinstance(self.source, Chiller|AbsorptionChiller|DistrictCooling)
    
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
                "Water Inlet Node Name": f"CoolingCOil_for_{self.idf_get_objname(zone)} Water InletNode",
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
            
            nonusedsource = Chiller(
                f"NonUsedChiller_for_{self.idf_get_objname(zone)}",
                1E-10,
                1E-10,
                "turbo",
                OpenSingleSpeedCoolingTower(
                    f"NonUsedCoolingTower_for_{self.idf_get_objname(zone)}",
                    1E-10
                )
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
        nonusedloop_demandspliter_obj = [obj for obj in nonusedloop_obj if (obj.idd.name == "Connector:Splitter") and obj["Name"] == nonusedsource.idf_demandsplittername][0]
        num_current_branches = DemandBranchAppender.count_current_branches_connector(nonusedloop_demandspliter_obj)
        nonusedloop_demandspliter_obj[f"Outlet Branch {num_current_branches+1} Name"] = f"NonUsed_{self.idf_get_demandbranchname(zone)}"
        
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

    
class Radiator(SupplySystem):
    
    def __init__(self,
        name:str,
        capacity:int|float   ,
        source  :SourceSystem,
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
        if isinstance(self.source, SteamBoiler):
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
        
        if (not self.heatable and for_heating) or (not self.coolable and for_cooling):
            raise ValueError(
                f"그런건 못해요..."
            )

        is_steam = isinstance(self.source, SteamBoiler)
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
        source:SourceSystem,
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
    
    def __init__(self,
        name      :str,
        fuel      :Fuel,
        efficiency:int|float,
        ) -> None:
        
        # user property
        self.name = name
        
        # fundamental properties
        self.fuel       = fuel
        self.efficiency = efficiency
        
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
    
    def to_idf_object(self) -> list[IdfObject]:
        
        return []
    
    
    """ representation
    """
    
    def __str__(self) -> str:
        return f"DemesticHotWater {self.name} (fuel: {self.fuel}, eff.:{self.efficiency*Unit.NONE2PRC:.1f}%)"
    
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
        ) -> None:
        
        self.name = name
        self.heating_efficiency = heating_efficiency
        self.cooling_efficiency = cooling_efficiency
        
    def to_idf_object(self) -> list[IdfObject]:
        
        return []
    
    
class PhotoVoltaicPanel:
    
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
    

class WindTurbine:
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
    
    
    
    
    
    
    
    
    
    
    
    
    
    
    
