
# ------------------------------------------------------------------------ #
#                                  MODULES                                 #
# ------------------------------------------------------------------------ #

# built-in modules
from __future__ import annotations
from enum   import Enum
from typing import Literal
import warnings

# third-party modules

# local modules
from ..imugi import (
    IdfObject,
    IDF      ,
)
from ..launcher import (
    EnergyPlusResult
)
from ..common import (
    Version,
    Setting,
)
from .construction import (
    Material    ,
    Construction,
    AirBoundary ,
)
from .shape import (
    Surface    ,
    Zone       ,
)
from .hvac import (   
    ChilledWaterSourceGroup,
    HotWaterSourceGroup,
    RefrigerantSourceGroup,
    WaterSourceHeatPump,
    GroundSourceHeatPump,
    DomesticHotWater  ,
    DemandBranchAppender,
    EnergyRecoveryVentilator,
    EquipmentListAppender,
    PrimaryAirSystemAppender,
    SupplyGroup      ,
    Generator        ,
    FuelCell         ,
    ElectricStorage  ,
    EnergyPlusAutosizer,
    DomesticHotWaterDispatch,
    EnergyPlusRotation,
)
from .profile import (
    Schedule    ,
    ScheduleType,
    Profile     ,
)
from .weather import (
    EnergyPlusWeather,
)
from ..constants import (
    THERMAL
)

# ---------------------------------------------------------------------------- #
#                                    CLASSES                                   #
# ---------------------------------------------------------------------------- #


class Terrain(str, Enum):
    
    COUNTRY ="Country"
    SUBURBS ="Suburbs"
    CITY    ="City"
    OCEAN   ="Ocean"
    URBAN   ="Urban"

class EnergyModel:

    def __init__(self,
        name      :str,
        north_axis:int|float=0,
        terrain   :str=Terrain.SUBURBS,
        zone      :list[Zone]=None,
        *,
        generators:list[Generator]=None,
        hotwater:list[HotWaterSourceGroup]=None
        ) -> None:

        self.name = name
        self.north_axis = north_axis
        self.terrain = terrain
        self.zone = zone if zone is not None else []
        self.generators = generators if generators is not None else []
        self.hotwater = hotwater if hotwater is not None else []
    @property
    def surfaces(self) -> list[Surface]:
        return sum([zone.surface for zone in self.zone], start=[])
    
    @property
    def used_constructions(self) -> list[Construction]:
        return [construction for construction in set(surface.construction for surface in self.surfaces) if isinstance(construction, Construction)]
    
    @property
    def used_layers(self) -> list[Material]:
        return list(set(sum([construction.layers for construction in self.used_constructions],start=[])))
    
    @property
    def used_profiles(self) -> list[Profile]:
        return list({zone.profile.name: zone.profile for zone in self.zone}.values())
    
    @property
    def conditioned_zones(self) -> list[Zone]:
        return [zone for zone in self.zone if zone.is_conditioned]
    
    @property
    def unconditioned_zones(self) -> list[Zone]:
        return [zone for zone in self.zone if not zone.is_conditioned]

    """ idf-related
    """
    
    @staticmethod
    def create_default_idf() -> IDF:
        
        # default runnable IDF and settings
        idf = IDF(ensure_validity=False)
        idf["SimulationControl"].append(["Yes","Yes","Yes","No","Yes","No"])
        idf["SizingPeriod:WeatherFileDays"].append(["DesignWinter",1,1,1,31])
        idf["SizingPeriod:WeatherFileDays"].append(["DesignSummer",8,1,8,31])
        idf["Timestep"].append({"Number of Timesteps per Hour": 6})
        idf["RunPeriod"].append(["Year-Round", 1, 1, Setting.DEFAULT_YEAR, 12, 31, Setting.DEFAULT_YEAR])
        idf["GlobalGeometryRules"][0] =IdfObject("GlobalGeometryRules", ["UpperLeftCorner", "CounterClockwise", "Relative"])
        
        # EnergyPlus 26.2 HVACSystemRootFindingAlgorithm:
        # https://bigladdersoftware.com/epx/docs/26-2/input-output-reference/group-simulation-parameters.html
        idf["HVACSystemRootFindingAlgorithm"].append(["RegulaFalsiThenBisection", 5])
        
        # global objects
        for schedule_type in ScheduleType:
            idf.append(schedule_type.to_idf_object())
        idf["Schedule:Compact"].append(["ALLON" , "", "Through: 12/31", "For: AllDays", "Until: 24:00", 1])
        idf["Schedule:Compact"].append(["ALLOFF", "", "Through: 12/31", "For: AllDays", "Until: 24:00", 0])
        
        # assumptions
        idf["Schedule:Constant"].append(["$DEFAULT$PEOPLEACTIVITY", ScheduleType.REAL, THERMAL.PEOPLE_ACTIVITY_LEVEL.value])
        
        # primary outputs
        idf["OutputControl:Table:Style"].append(["COMMA", "JtoKWH"])
        idf["Output:Table:SummaryReports"].append([
            "EndUseEnergyConsumptionElectricityMonthly",
            "EndUseEnergyConsumptionNaturalGasMonthly" ,
            "EndUseEnergyConsumptionDieselMonthly"     ,
            "EndUseEnergyConsumptionFuelOilMonthly"    ,
            "EndUseEnergyConsumptionCoalMonthly"       ,
            "EndUseEnergyConsumptionPropaneMonthly"    ,
            "EndUseEnergyConsumptionGasolineMonthly"   ,
            "EndUseEnergyConsumptionOtherFuelsMonthly" ,
        ])
        
        # Occupied unmet hours and mean temperatures during those hours.
        idf["OutputControl:ReportingTolerances"].append([0.5, 0.5])

        table = ["EPS_UNMET_ANNUAL", None, None]
        for mode in ("Heating", "Cooling"):
            table += [
                f"Zone {mode} Setpoint Not Met While Occupied Time", "HoursNonZero", 6,
                "Zone Mean Air Temperature", "SumOrAverageDuringHoursShown", 6,
                f"Zone Thermostat {mode} Setpoint Temperature", "SumOrAverageDuringHoursShown", 6,
            ]
        idf["Output:Table:Annual"].append(table)

        
        idf["Output:Table:Monthly"].append([
            "ElectricityBalanceMonthly",
            3,

            "ElectricityProduced:Facility",
            "SumOrAverage",

            "ElectricitySurplusSold:Facility",
            "SumOrAverage",

            "ElectricityPurchased:Facility",
            "SumOrAverage",
        ])
        
        idf["Output:Table:Monthly"].append([
            "EPS_DISTRICT_MONTHLY",
            3,

            "DistrictHeatingWater:Plant",
            "SumOrAverage",

            "DistrictCooling:Plant",
            "SumOrAverage",
        ])
        
        return idf
    
    @staticmethod
    def add_demand_system(idf: IDF, zone: Zone) -> str:
        """Add demand templates and return the expanded unit name."""
        if not zone.is_conditioned:
            raise ValueError(f"Zone {zone.name!r} is not conditioned.")

        if any(
            obj["Zone Name"] == zone.name
            for obj in idf["HVACTemplate:Zone:IdealLoadsAirSystem"]
        ):
            raise ValueError(
                f"IdealLoads template already exists for {zone.name!r}."
            )

        # Combine effective availability separately for heating and cooling.
        availability = {}

        for mode, capability in (
            ("Heating", "heatable"),
            ("Cooling", "coolable"),
        ):
            combined = None

            for system, override in zip(
                zone.supply.systems,
                zone.supply.availabilities,
            ):
                if not getattr(system, capability):
                    continue

                effective = (
                    override
                    if override is not None
                    else zone.profile.hvac_availability
                )

                if not isinstance(effective, Schedule):
                    raise ValueError(
                        f"Missing HVAC availability for zone {zone.name!r}."
                    )

                positive = effective > 0
                combined = (
                    positive
                    if combined is None
                    else combined | positive
                )

            if combined is None:
                availability[mode] = "ALLOFF"
            else:
                combined.name = (
                    f"EPS_DEMAND_AVAIL_{mode.upper()}:{zone.name}"
                )
                idf.append(combined.to_idf_object())
                availability[mode] = combined.name

        # Thermostat template using the existing temperature schedules.
        thermostat = f"EPS_DEMAND_THERMOSTAT:{zone.name}"

        idf["HVACTemplate:Thermostat"].append({
            "Name": thermostat,
            "Heating Setpoint Schedule Name": (
                zone.profile.heating_setpoint.name
            ),
            "Cooling Setpoint Schedule Name": (
                zone.profile.cooling_setpoint.name
            ),
        })

        # IdealLoads template.
        idf["HVACTemplate:Zone:IdealLoadsAirSystem"].append({
            "Zone Name": zone.name,
            "Template Thermostat Name": thermostat,
            "System Availability Schedule Name": "ALLON",
            "Maximum Heating Supply Air Temperature": 50.0,
            "Minimum Cooling Supply Air Temperature": 13.0,
            "Maximum Heating Supply Air Humidity Ratio": 0.0156,
            "Minimum Cooling Supply Air Humidity Ratio": 0.0077,
            "Heating Limit": "NoLimit",
            "Cooling Limit": "NoLimit",
            "Heating Availability Schedule Name": availability["Heating"],
            "Cooling Availability Schedule Name": availability["Cooling"],
            "Dehumidification Control Type": "None",
            "Humidification Control Type": "None",
            "Outdoor Air Method": "None",
            "Demand Controlled Ventilation Type": "None",
            "Outdoor Air Economizer Type": "NoEconomizer",
            "Heat Recovery Type": "None",
        })

        # Actual equipment name generated by ExpandObjects.
        return f"{zone.name} Ideal Loads Air System"

    @staticmethod
    def add_demand_outputs(idf: IDF, names: list[str]) -> None:
        """Output sensible demand in kWh using the existing JtoKWH table setting."""
        if not names:
            return

        last_key = f"Output Variable or Meter Name {len(names)}"
        if last_key not in idf.idd["Meter:Custom"].allowed_keys:
            raise ValueError(
                f"Meter:Custom capacity is too small for {len(names)} systems; "
                "increase the startup hotfix capacity and regenerate the IDF."
            )

        table = ["EPS_DEMAND_MONTHLY", 6]

        for mode in ("Heating", "Cooling"):
            meter = f"EPS_DEMAND_{mode.upper()}"
            variable = f"Zone Ideal Loads Zone Sensible {mode} Energy"
            fields = [meter, "Generic"]

            for name in names:
                fields.extend([name, variable])

            idf["Meter:Custom"].append(fields)
            table.extend([meter, "SumOrAverage"])

        idf["Output:Table:Monthly"].append(table)
    
    def add_hotwater_system(self,
        idf:IDF,
        mode:str,
        created_sources:set,
        *,
        coldwater_temperature:int|float|None=DomesticHotWater.COLD_TEMPERATURE,
        source_temperatures:dict|None=None,
        ) -> None:
        zones = [
            zone for zone in self.zone
            if zone.profile.hotwater is not None and zone.profile.hotwater.max > 0 and zone.floor_area > 0
        ]
        if not zones or (mode == "use" and not self.hotwater):
            return
        if mode == "demand":
            systems = [DomesticHotWater("DHW")]
        else:
            # Keep the former per-unit split across loops. EnergyPlus dispatches each loop.
            count = sum(len(source.systems) for source in self.hotwater)
            systems = [
                DomesticHotWater(f"DHW_{index}", source, len(source.systems) / count)
                for index, source in enumerate(self.hotwater, start=1)
            ]
        for system in systems:
            source = system.source
            if source is not None and source not in created_sources:
                # Size the dedicated pump and loop for all fixtures, even with parallel sources.
                flow = sum(system.idf_get_peak_flow_rate(zone) for zone in zones)
                idf.append(*source.to_idf_object(dhw_design_flow=flow, source_temperatures=source_temperatures))
                created_sources.add(source)
            for zone in zones:
                idf.append(*system.to_idf_object(zone, coldwater_temperature=coldwater_temperature))
                if source is not None:
                    DemandBranchAppender(system, zone).run(idf)
            table = [f"EPS_{system.name}_MONTHLY", 6]
            for output, fields in system.idf_get_outputvariables(zones).items():
                meter = f"EPS_{system.name}_{output.upper()}"
                idf["Meter:Custom"].append([meter, "Generic", *fields])
                table.extend([meter, "SumOrAverage"])
            idf["Output:Table:Monthly"].append(table)

    def add_fuel_cell_hotwater_preheat(self,
        idf    :IDF,
        systems:list[FuelCell],
        ) -> None:
        
        if not systems or not self.hotwater or DomesticHotWater.COLDWATER_TEMPERATURE_SCHEDULE_NAME not in idf["Schedule:Constant"].names:
            return
        
        zones = [
            zone for zone in self.zone
            if zone.profile.hotwater is not None and zone.profile.hotwater.max > 0 and zone.floor_area > 0
        ]
        if not zones:
            return
        
        # Equivalent DHW preheat: no thermal storage or distribution loss.
        # E+ 26.2: WaterUse.cc and MicroturbineElectricGenerator.cc.
        # Site:WaterMainsTemperature uses 10°C by default or the native EPW correlation.
        # EnergyPlus 26.2 I/O Reference, Site Mains Water Temperature:
        # https://bigladdersoftware.com/epx/docs/26-2/input-output-reference/group-location-climate-weather-file-access.html#site-mains-water-temperature-c
        cpv = DomesticHotWater.HEAT_PER_LITER * 3600000 / (
            DomesticHotWater.TARGET_TEMPERATURE - DomesticHotWater.COLD_TEMPERATURE
        )
        idf["EnergyManagementSystem:Sensor"].append([
            "DHWMains", "Environment", "Site Mains Water Temperature",
        ])
        fixture = DomesticHotWater("DHW")
        flows = {}
        for zone in zones:
            name = zone.profile.hotwater.name
            flows[name] = flows.get(name, 0) + fixture.idf_get_peak_flow_rate(zone)
        
        lines = [
            f"SET DeltaT = @Max 0 ({DomesticHotWater.TARGET_TEMPERATURE} - DHWMains)",
            "SET QDHW = 0",
            "SET QAvailable = 0",
        ]
        for index, (name, flow) in enumerate(flows.items(), start=1):
            sensor = f"DHWDraw{index}"
            idf["EnergyManagementSystem:Sensor"].append([sensor, name, "Schedule Value"])
            # Heat demand [W] = draw flow [m3/s] * volumetric heat capacity [J/m3-K] * actual delta T [K].
            lines.append(f"SET QDHW = QDHW + {sensor} * {flow * cpv} * DeltaT")
        
        for index, system in enumerate(systems, start=1):
            sensor = f"DHWFC{index}"
            idf["EnergyManagementSystem:Sensor"].append([
                sensor, system.idf_objname, "Generator Produced AC Electricity Rate",
            ])
            lines.append(f"SET QAvailable = QAvailable + {sensor} * {system.heat_recovery_efficiency / system.electric_efficiency}")
        
        idf["EnergyManagementSystem:Sensor"].append([
            "DHWColdPrevious", DomesticHotWater.COLDWATER_TEMPERATURE_SCHEDULE_NAME, "Schedule Value",
        ])
        idf["EnergyManagementSystem:Actuator"].append([
            "DHWColdAct", DomesticHotWater.COLDWATER_TEMPERATURE_SCHEDULE_NAME, "Schedule:Constant", "Schedule Value",
        ])
        report_lines = lines.copy()
        # Use current recovery only. No storage transfers heat between draws.
        lines += [
            "IF QDHW > 0",
            "SET QRecovery = @Min QDHW QAvailable",
            "SET DHWColdAct = DHWMains + QRecovery / QDHW * DeltaT",
            "ELSE",
            "SET DHWColdAct = DHWMains",
            "ENDIF",
        ]
        idf["EnergyManagementSystem:Program"].append(["DHWPreheat", *lines])
        idf["EnergyManagementSystem:ProgramCallingManager"].append([
            "DHWPreheatManager", "InsideHVACSystemIterationLoop", "DHWPreheat",
        ])
        
        report_lines += [
            "SET QApplied = 0",
            "IF DeltaT > 0",
            "SET QApplied = QDHW * (DHWColdPrevious - DHWMains) / DeltaT",
            "ENDIF",
            "SET QRequested = @Min QDHW QAvailable",
            "SET EApplied = QApplied * SystemTimeStep * 3600",
            "SET EOver = (@Max 0 (QApplied - QRequested)) * SystemTimeStep * 3600",
            "SET EUnder = (@Max 0 (QRequested - QApplied)) * SystemTimeStep * 3600",
        ]
        report = "ReportDHWPreheat"
        idf["EnergyManagementSystem:Program"].append([report, *report_lines])
        idf["EnergyManagementSystem:ProgramCallingManager"].append([
            f"{report}Manager", "EndOfSystemTimestepBeforeHVACReporting", report,
        ])
        table = ["EPS_DHW_RECOVERY_MONTHLY", 6]
        for name, variable in (("APPLIED", "EApplied"), ("OVER", "EOver"), ("UNDER", "EUnder")):
            output = f"DHW Preheat {name}"
            meter  = f"EPS_DHW_RECOVERY_{name}"
            idf["EnergyManagementSystem:OutputVariable"].append([
                output, variable, "Summed", "SystemTimestep", report, "J",
            ])
            idf["Meter:Custom"].append([meter, "Generic", "EMS", output])
            table.extend([meter, "SumOrAverage"])
        idf["Output:Table:Monthly"].append(table)

    @staticmethod
    def add_generation_utilization_outputs(idf:IDF) -> None:
        """Report source-attributed AC electricity used onsite, at system timestep."""
        generation = (
            ("PV", "ElectricLoadCenter:Inverter:Simple", "Name", "Inverter AC Output Electricity Rate"),
            ("Wind", "Generator:WindTurbine", "Name", "Generator Produced AC Electricity Rate"),
            ("FC", "Generator:MicroTurbine", "Name", "Generator Produced AC Electricity Rate"),
        )
        if not any(len(idf[kind]) for _, kind, _, _ in generation):
            return

        # Reporting only: no actuators. EP 26.2 ElectricPowerServiceManager.cc.
        # PV and wind have equal priority; ESS charges from their excess and
        # discharges before residual fuel-cell generation.
        program = "ReportGenerationUse"
        lines = []
        for name, kind, key, variable in generation:
            lines.append(f"SET Gen{name} = 0")
            for index, obj in enumerate(idf[kind], start=1):
                sensor = f"Gen{name}Rate{index}"
                idf["EnergyManagementSystem:Sensor"].append([sensor, obj[key], variable])
                lines.append(f"SET Gen{name} = Gen{name} + (@Max 0 {sensor})")

        for name, variable in (
            ("GenProduced", "Facility Total Produced Electricity Rate"),
            ("GenSurplus", "Facility Total Surplus Electricity Rate"),
        ):
            idf["EnergyManagementSystem:Sensor"].append([name, "Whole Building", variable])
        lines += [
            "SET GenSeconds = SystemTimeStep * 3600",
            "SET GenRenew = GenPV + GenWind",
            "SET GenPVShare = 0",
            "IF GenRenew > 0",
            "SET GenPVShare = GenPV / GenRenew",
            "ENDIF",
            "SET GenDischargePV = 0",
            "SET GenDischargeWind = 0",
            "SET GenCharge = 0",
        ]
        storage = idf["ElectricLoadCenter:Storage:Simple"]
        if len(storage):
            # Current EPlusSimple combines all ESS into one AC bank; initial
            # charge equals minimum SOC. Native EP resets it after warmup.
            obj = storage[0]
            eta_c = obj["Nominal Energetic Efficiency for Charging"]
            eta_d = obj["Nominal Discharging Energetic Efficiency"]
            for variable in ("GenStoredPV", "GenStoredWind"):
                idf["EnergyManagementSystem:GlobalVariable"].append([variable])
            reset = "ResetGenerationUse"
            idf["EnergyManagementSystem:Program"].append([
                reset, "SET GenStoredPV = 0", "SET GenStoredWind = 0",
            ])
            for point in ("BeginNewEnvironment", "AfterNewEnvironmentWarmUpIsComplete"):
                idf["EnergyManagementSystem:ProgramCallingManager"].append([
                    reset + point, point, reset,
                ])
            for name, variable in (
                ("GenChargeRate", "Electric Storage Charge Power"),
                ("GenDischargeRate", "Electric Storage Discharge Power"),
            ):
                idf["EnergyManagementSystem:Sensor"].append([name, obj["Name"], variable])
            lines += [
                "SET GenCharge = @Min GenRenew (@Max 0 GenChargeRate)",
                "SET GenDischarge = @Max 0 GenDischargeRate",
                "SET GenStored = GenStoredPV + GenStoredWind",
                "IF GenStored > 0",
                "SET GenStoreShare = GenStoredPV / GenStored",
                f"SET GenWithdraw = @Min GenStored (GenDischarge * GenSeconds / {eta_d})",
                f"SET GenDischargePV = GenWithdraw * GenStoreShare * {eta_d} / GenSeconds",
                f"SET GenDischargeWind = GenWithdraw * (1 - GenStoreShare) * {eta_d} / GenSeconds",
                "SET GenStoredPV = @Max 0 (GenStoredPV - GenWithdraw * GenStoreShare)",
                "SET GenStoredWind = @Max 0 (GenStoredWind - GenWithdraw * (1 - GenStoreShare))",
                "ENDIF",
                f"SET GenStoredPV = GenStoredPV + GenCharge * GenPVShare * GenSeconds * {eta_c}",
                f"SET GenStoredWind = GenStoredWind + GenCharge * (1 - GenPVShare) * GenSeconds * {eta_c}",
            ]

        lines += [
            "SET GenAvailablePV = GenPV - GenCharge * GenPVShare + GenDischargePV",
            "SET GenAvailableWind = GenWind - GenCharge * (1 - GenPVShare) + GenDischargeWind",
            "SET GenAvailable = GenAvailablePV + GenAvailableWind",
            "SET GenOnsite = @Max 0 (GenProduced - GenSurplus)",
            "SET GenRenewUsed = @Min GenOnsite GenAvailable",
            "SET GenUsedPV = 0",
            "SET GenUsedWind = 0",
            "IF GenAvailable > 0",
            "SET GenUsedPV = GenRenewUsed * GenAvailablePV / GenAvailable * GenSeconds",
            "SET GenUsedWind = GenRenewUsed * GenAvailableWind / GenAvailable * GenSeconds",
            "ENDIF",
            "SET GenUsedFC = (@Min GenFC (@Max 0 (GenOnsite - GenRenewUsed))) * GenSeconds",
        ]
        idf["EnergyManagementSystem:Program"].append([program, *lines])
        idf["EnergyManagementSystem:ProgramCallingManager"].append([
            f"{program}Manager", "EndOfSystemTimestepBeforeHVACReporting", program,
        ])
        table = ["EPS_GENERATION_USE_MONTHLY", 6]
        for name, variable in (("PV", "GenUsedPV"), ("WIND", "GenUsedWind"), ("FUEL_CELL", "GenUsedFC")):
            output = f"Generation Used {name}"
            meter = f"EPS_GENERATION_USED_{name}"
            idf["EnergyManagementSystem:OutputVariable"].append([
                output, variable, "Summed", "SystemTimestep", program, "J",
            ])
            idf["Meter:Custom"].append([meter, "Generic", "EMS", output])
            table.extend([meter, "SumOrAverage"])
        idf["Output:Table:Monthly"].append(table)

    @staticmethod
    def add_fuel_cell_outputs(idf:IDF, systems:list[FuelCell]) -> None:
        
        if not systems:
            return
        
        table = ["EPS_FUEL_CELL_MONTHLY", 6]
        
        for output in ("electricity", "naturalgas", "heat_recovery"):
            meter = f"EPS_FUEL_CELL_{output.upper()}"
            fields = [meter, "Generic"]
            
            for system in systems:
                fields.extend(system.idf_outputvariables[output])
            
            idf["Meter:Custom"].append(fields)
            table.extend([meter, "SumOrAverage"])
        
        idf["Output:Table:Monthly"].append(table)
        
    @staticmethod
    def add_fuel_cell_demand_meter(
        idf:IDF,
        system:FuelCell,
        previous_systems:list[FuelCell],
        ) -> str:

        meter = f"Demand4{system.idf_objname}"
        fields = [meter, "Electricity", "Electricity:Facility"]

        for object_type, source_meter in (
            ("Generator:Photovoltaic", "Photovoltaic:ElectricityProduced"),
            ("Generator:WindTurbine", "WindTurbine:ElectricityProduced"),
            ("ElectricLoadCenter:Storage:Simple", "ElectricStorage:ElectricityProduced"),
            ("ElectricLoadCenter:Inverter:Simple", "PowerConversion:ElectricityProduced"),
        ):
            if idf[object_type]:
                fields.extend([None, source_meter])

        for previous_system in previous_systems:
            fields.extend(previous_system.idf_outputvariables["electricity"])

        idf["Meter:CustomDecrement"].append(fields)

        return meter

    @staticmethod
    def add_free_cooling_sizing_control(idf:IDF) -> None:

        names = [
            obj["Name"]
            for obj in idf["ZoneVentilation:DesignFlowRate"]
            if obj["Name"].startswith("FreeCooling:")
        ]
        if not names:
            return

        sizing_count = sum(len(idf[kind]) for kind in (
            "SizingPeriod:DesignDay",
            "SizingPeriod:WeatherFileDays",
            "SizingPeriod:WeatherFileConditionType",
        ))

        # E+ 26.2 EMS: CurrentEnvironment, Null, Zone Ventilation actuator.
        # https://bigladdersoftware.com/epx/docs/26-2/ems-application-guide/ems-application-guide.html
        actuators = [f"EPS_FREE_COOLING_{index}" for index in range(len(names))]
        for actuator, name in zip(actuators, names):
            idf["EnergyManagementSystem:Actuator"].append([
                actuator, name, "Zone Ventilation", "Air Exchange Flow Rate",
            ])

        idf["EnergyManagementSystem:Program"].append([
            "EPS_FREE_COOLING_SIZING",
            "SET Gate = NULL",
            f"IF CurrentEnvironment <= {sizing_count}",
            "SET Gate = 0",
            "ENDIF",
            *[f"SET {actuator} = Gate" for actuator in actuators],
        ])
        idf["EnergyManagementSystem:ProgramCallingManager"].append([
            "EPS_FREE_COOLING_SIZING_MANAGER",
            "BeginZoneTimestepBeforeInitHeatBalance",
            "EPS_FREE_COOLING_SIZING",
        ])

    @staticmethod
    def add_absorption_chiller_outputs(idf:IDF) -> None:

        names = [
            obj["Name"]
            for obj in idf["DistrictHeating:Water"]
            if "_in_Generator_for_HotWaterAbsorptionChiller_named_" in obj["Name"]
        ]

        if not names:
            return

        meter = "EPS_DISTRICT_ABSORPTION_COOLING"
        fields = [meter, "DistrictHeatingWater"]

        for name in names:
            fields.extend([name, "District Heating Water Energy"])

        idf["Meter:Custom"].append(fields)

        idf["Output:Table:Monthly"].append([
            "EPS_ABSORPTION_DISTRICT_MONTHLY",
            3,
            meter,
            "SumOrAverage",
        ])

    def add_auxiliary_outputs(self, idf:IDF) -> None:
        """Report fan/pump electricity by the end use each device serves."""

        # KICT/MOLIT (2014), Evaluation Method Standardization, pp.114–119,
        # 156–158, 193–194, 223–225, 233–240:
        # AHU/ERV fans belong to ventilation; HVAC and DHW auxiliaries follow their load.
        # https://www.codil.or.kr/filebank/original/RK/OTKCRK180189/OTKCRK180189.pdf
        # EnergyPlus 26.2 I/O Reference: Meter:Custom, EMS Sensor and OutputVariable.
        # Custom meters classify existing electricity, not additional Facility consumption.
        pumps = {
            obj["Name"]: obj
            for kind in ("Pump:VariableSpeed", "Pump:ConstantSpeed", "Pump:VariableSpeed:Condensate")
            for obj in idf[kind]
        }
        fans = {
            obj["Name"]: obj
            for kind in ("Fan:OnOff", "Fan:ConstantVolume", "Fan:SystemModel")
            for obj in idf[kind]
        }
        table = ["EPS_AUXILIARY_MONTHLY", 6]
        fields = {use: [] for use in ("HEATING", "COOLING", "HOTWATER", "CIRCULATION")}

        def add_meter(report, name, pairs):
            if pairs:
                idf["Meter:Custom"].append([name, "Generic", *pairs])
                report.extend([name, "SumOrAverage"])

        def add_split_table(prefix, outputs):
            report = [f"{prefix}_MONTHLY", 6]
            for use, pairs in outputs.items():
                add_meter(report, f"{prefix}_{use}", pairs)
            idf["Output:Table:Monthly"].append(report)

        def add_split(prefix, power_sensors, heating_sensors, other_sensors, other_use, report_load=False, idle_use=None):
            # Allocate actual system-timestep electric energy by coil rate (DX)
            # or branch mass flow (shared heating/DHW plant).
            # Report idle energy separately so the GRR can allocate it without loss.
            def add_sensors(label, sensors):
                names = []
                for index, (key, variable) in enumerate(sensors, start=1):
                    name = f"{prefix}_{label}{index}"
                    idf["EnergyManagementSystem:Sensor"].append([name, key, variable])
                    names.append(name)
                # Keep Erl lines short even with hundreds of demand branches.
                lines = [f"SET {label} = 0"]
                for start in range(0, len(names), 8):
                    group = " + ".join(names[start:start + 8])
                    lines.append(f"SET {label} = {label} + {group}")
                return lines

            sensor_lines = (
                add_sensors("P", power_sensors)
                + add_sensors("H", heating_sensors)
                + add_sensors("O", other_sensors)
            )
            program = f"{prefix}_Report"
            idf["EnergyManagementSystem:Program"].append([
                program,
                *sensor_lines,
                "SET H = @Max 0 H",
                "SET O = @Max 0 O",
                "SET E = P * SystemTimeStep * 3600",
                *([
                    "SET ELoadHeat = H * SystemTimeStep * 3600",
                    "SET ELoadOther = O * SystemTimeStep * 3600",
                ] if report_load else []),
                "SET EHeat = 0",
                "SET EOther = 0",
                "SET EIdle = 0",
                "IF H + O > 0",
                "SET EHeat = E * H / (H + O)",
                "SET EOther = E - EHeat",
                "ELSE",
                "SET EHeat = E" if idle_use == "HEATING" else
                "SET EOther = E" if idle_use == other_use else "SET EIdle = E",
                "ENDIF",
            ])
            idf["EnergyManagementSystem:ProgramCallingManager"].append([
                f"{program}_Manager", "EndOfSystemTimestepBeforeHVACReporting", program,
            ])
            outputs = {}
            variables = [("HEATING", "EHeat"), (other_use, "EOther"), ("IDLE", "EIdle")]
            if report_load:
                variables += [("LOAD_HEATING", "ELoadHeat"), (f"LOAD_{other_use}", "ELoadOther")]
            for use, variable in variables:
                output = f"{prefix}_{use} Energy"
                idf["EnergyManagementSystem:OutputVariable"].append([
                    output, variable, "Summed", "SystemTimestep", program, "J",
                ])
                outputs[use] = ["EMS", output]
            return outputs

        # DHW pumps: inspect actual demand branches after DHW is appended.
        # The source-side pump of a water/ground HP follows the same load-side split.
        for index, source in enumerate(self.hotwater, start=1):
            if source.idf_loopname not in idf["PlantLoop"].names:
                continue

            branches = idf["BranchList"][source.idf_demandbranchlistname]
            heating_nodes = []
            hotwater_nodes = []
            for key, name in branches.items():
                if not key.startswith("Branch ") or not name:
                    continue
                branch = idf["Branch"][name]
                kind = branch["Component 1 Object Type"]
                node = branch["Component 1 Inlet Node Name"]
                if kind == "WaterUse:Connections":
                    hotwater_nodes.append(node)
                elif not kind.startswith(("Pipe:", "Pump:")):
                    heating_nodes.append(node)
            if not hotwater_nodes:
                continue

            names = [
                f"VSDPump_for_{source.idf_objname}",
                f"ConstantPump_for_{source.idf_objname}",
                *[
                    f"VSDPump_for_SourceLoop_for_{system.idf_get_objname(source, i)}"
                    for i, system in enumerate(source.systems)
                ],
            ]
            names = [name for name in names if name in pumps]
            if not heating_nodes:
                for name in names:
                    pumps[name]["End-Use Subcategory"] = "EPS_HOTWATER"
            elif names:
                for name in names:
                    pumps[name]["End-Use Subcategory"] = "EPS_SHARED_HOTWATER"
                prefix = f"EPS_AUX_SHARED_{index}"
                outputs = add_split(
                    prefix,
                    [(name, "Pump Electricity Rate") for name in names],
                    [(node, "System Node Mass Flow Rate") for node in heating_nodes],
                    [(node, "System Node Mass Flow Rate") for node in hotwater_nodes],
                    "HOTWATER",
                )
                add_split_table(prefix, outputs)

        # VRF/DX indoor fans: cooling/heating mode is determined by actual coil load.
        # Their fan mode is cycling, so EIdle should be negligible.
        index = 0
        batch = 0
        dx_outputs = {"HEATING": [], "COOLING": [], "IDLE": []}
        vrf_terminals = {
            terminal["Zone Terminal Unit Name"]: terminal
            for terminal in idf["ZoneHVAC:TerminalUnit:VariableRefrigerantFlow"]
        }
        for terminal in vrf_terminals.values():
            fan = terminal["Supply Air Fan Object Name"]
            if fans[fan]["End-Use Subcategory"] != "EPS_DX_INDOOR":
                continue
            index += 1
            outputs = add_split(
                f"EPS_DX_{index}",
                [(fan, "Fan Electricity Rate")],
                [(terminal["Heating Coil Object Name"], "Heating Coil Heating Rate")],
                [(terminal["Cooling Coil Object Name"], "Cooling Coil Total Cooling Rate")],
                "COOLING",
            )
            for use, pairs in outputs.items():
                dx_outputs[use].extend(pairs)
            # Existing IDD hotfix supports 1200 key/variable pairs per custom meter.
            if index % 1000 == 0:
                batch += 1
                add_split_table(f"EPS_AUX_DX_{batch}", dx_outputs)
                dx_outputs = {"HEATING": [], "COOLING": [], "IDLE": []}
        if any(dx_outputs.values()):
            add_split_table(f"EPS_AUX_DX_{batch + 1}", dx_outputs)

        # EP 26.2 HVACVariableRefrigerantFlow.cc registers crankcase heater
        # electricity under Cooling even during heating. Separate it by VRF
        # outdoor unit actual mode; retain idle as its own metered quantity.
        for index, outdoor in enumerate(idf["AirConditioner:VariableRefrigerantFlow"], start=1):
            name = outdoor["Heat Pump Name"]
            terminal_list = idf["ZoneTerminalUnitList"][
                lambda obj: obj["Zone Terminal Unit List Name"] == outdoor["Zone Terminal Unit List Name"]
            ][0]
            terminals = [
                vrf_terminals[name]
                for key, name in terminal_list.items()
                if key.startswith("Zone Terminal Unit Name ") and name
            ]
            heatable = any(terminal["Heating Coil Object Name"] for terminal in terminals)
            coolable = any(terminal["Cooling Coil Object Name"] for terminal in terminals)
            idle_use = "HEATING" if heatable and not coolable else "COOLING" if coolable and not heatable else None
            prefix = f"EPS_CRANKCASE_{index}"
            outputs = add_split(
                prefix,
                [(name, "VRF Heat Pump Crankcase Heater Electricity Rate")],
                [(name, "VRF Heat Pump Total Heating Rate")],
                [(name, "VRF Heat Pump Total Cooling Rate")],
                "COOLING",
                report_load=True,
                idle_use=idle_use,
            )
            add_split_table(prefix, outputs)

        # Remaining fans/pumps have an explicit fixed end use set in their builders.
        for objects, enduse in ((fans, "Fans"), (pumps, "Pumps")):
            categories = {obj["End-Use Subcategory"] for obj in objects.values()}
            for category in categories:
                if category in ("EPS_DX_INDOOR", "EPS_SHARED_HOTWATER"):
                    continue
                use = category.removeprefix("EPS_")
                # Native subcategory meter aggregates all objects of this category.
                fields[use].extend([None, f"{category}:{enduse}:Electricity"])

        # Any mechanical ZoneVentilation objects report fan electricity by zone.
        # Native ERV component fans are already included in EPS_CIRCULATION above.
        for zone in {
            obj["Zone or ZoneList or Space or SpaceList Name"]
            for obj in idf["ZoneVentilation:DesignFlowRate"]
            if obj["Ventilation Type"] != "Natural"
        }:
            fields["CIRCULATION"].extend([zone, "Zone Ventilation Fan Electricity Energy"])

        for use, pairs in fields.items():
            add_meter(table, f"EPS_AUX_{use}", pairs)

        if len(table) > 2:
            idf["Output:Table:Monthly"].append(table)

    def add_iso_ground_boundary(self, idf:IDF, weather:EnergyPlusWeather) -> None:

        ground_geometry = weather.get_iso_ground_geometry(self.zone)
        if ground_geometry is None:
            if any(srf["Outside Boundary Condition"] == "Ground" for srf in idf["BuildingSurface:Detailed"]):
                warnings.warn("ISO 13370 slab-on-ground: unsupported or unavailable ground geometry; existing ground boundary retained.")
            return

        monthly_indoor_temperatures = weather.get_iso_ground_indoor_temperatures(self.zone)

        soil_name = "EPS_ISO13370_SOIL"
        if soil_name in idf["Material"].names:
            return  # already applied to this IDF

        for surface in idf["BuildingSurface:Detailed"]:
            if surface["Surface Type"] != "Floor" or surface["Outside Boundary Condition"] != "Ground":
                continue

            construction = idf["Construction"][surface["Construction Name"]]
            layers = []
            resistance = 0
            for field in ["Outside Layer"] + [f"Layer {i}" for i in range(2,11)]:
                layer = construction[field]
                if not layer:
                    break
                if layer in idf["Material"].names:
                    material = idf["Material"][layer]
                    resistance += material["Thickness"] / material["Conductivity"]
                elif layer in idf["Material:NoMass"].names:
                    resistance += idf["Material:NoMass"][layer]["Thermal Resistance"]
                elif layer in idf["Material:AirGap"].names:
                    resistance += idf["Material:AirGap"][layer]["Thermal Resistance"]
                else:
                    break
                layers.append(layer)
            else:
                warnings.warn(f"ISO 13370 skipped {surface['Name']}: construction layer count exceeds IDF limit.")
                continue
            if not layers or layer or len(layers) > 8:
                warnings.warn(f"ISO 13370 skipped {surface['Name']}: unsupported floor construction.")
                continue

            objects = weather.to_idf_ground_boundary_object(
                surface["Name"], ground_geometry, resistance, monthly_indoor_temperatures,
            )
            if not objects:
                continue
            soil, virtual, _, boundary = objects
            idf.append(*objects)

            # Constructions are already generated per surface. Keep every original layer.
            for index, layer in enumerate([virtual["Name"],soil["Name"]] + layers):
                construction["Outside Layer" if index == 0 else f"Layer {index+1}"] = layer

            # Radiant floors already have a postprocessor-created internal heat source.
            # Shift source and sensor locations to retain their actual physical position.
            for internal_source in idf["ConstructionProperty:InternalHeatSource"]:
                if internal_source["Construction Name"] == construction["Name"]:
                    internal_source["Thermal Source Present After Layer Number"] += 2
                    internal_source["Temperature Calculation Requested After Layer Number"] += 2

            surface["Outside Boundary Condition"] = "OtherSideCoefficients"
            surface["Outside Boundary Condition Object"] = boundary["Name"]

    @staticmethod
    def add_supply_system(
        idf   :IDF,
        zone  :Zone,
        supply:SupplyGroup|EnergyRecoveryVentilator,
        ) -> None:

        supply_objects, postprocessors = supply.to_idf_object(zone)

        idf.append(*supply_objects)

        for processor in postprocessors:
            processor.run(idf)
            
        return
        
    def to_idf(self,
        mode:Literal["use","demand"]="use",
        *,
        weather:EnergyPlusWeather|None=None,
        ep_dir:str|None=None,
        ) -> IDF:
        
        from ..idd_capacity_hotfix import ensure_installed, check_idf
        ensure_installed() 
        
        # create default objects
        idf = EnergyModel.create_default_idf()
        if mode == "use" and weather is not None:
            periods = weather.get_sizing_period_objects(self)
            if periods:
                idf["SizingPeriod:WeatherFileDays"].clear()
                idf.append(*periods)
        if weather is not None:
            # E+ 26.2 Site:WaterMainsTemperature, CorrelationFromWeatherFile.
            # Christensen–Burch correlation, Hendron et al. (2004).
            # https://bigladdersoftware.com/epx/docs/26-2/engineering-reference/water-systems.html
            idf["Site:WaterMainsTemperature"].append(["CorrelationFromWeatherFile"])

        source_temperatures = {} if weather is None else {
            WaterSourceHeatPump: weather.get_water_source_temperatures(),
            GroundSourceHeatPump: weather.get_ground_source_temperatures(),
        }
        
        # building
        idf["building"].append({
            "Name"      : self.name,
            "North Axis": self.north_axis,
            "Terrain"   : self.terrain,
            "Solar Distribution": "MinimalShadowing",
        })        
        
        # constructions
        idf.append(*[layer.to_idf_object() for layer in self.used_layers])            
        for surface in self.surfaces:
            
            # surface construction
            if isinstance(surface.construction, Construction):
                idf.append(*surface.construction.to_idf_object(surface))
            
            if isinstance(surface.construction, AirBoundary):
                if surface.construction.name not in idf["Construction:AirBoundary"].names:
                    idf.append(*surface.construction.to_idf_object())
            
            # fenestration construction
            for window in surface.window:
                idf.append(*window.glazing.to_idf_object())
                    
            for door in surface.door:
                idf.append(*door.construction.to_idf_object())
                    
        # profile
        for profile in self.used_profiles:
            idf.append(*profile.to_idf_object())     
        
        # zones (zones, surfaces, loads, hvacs)
        for zone in self.zone:
            idf.append(*zone.to_idf_object(include_hvac=(mode=="use")))
            
        created_sources = set()
        if mode == "use":
            EnergyModel.add_free_cooling_sizing_control(idf)

            # HVAC: Source            
            for zone in self.conditioned_zones:
                for source in zone.supply.sources:

                    if source in created_sources:
                        continue
                    
                    source_objects = (
                        source.to_idf_object(source_temperatures=source_temperatures)
                        if isinstance(source, (HotWaterSourceGroup, ChilledWaterSourceGroup))
                        else source.to_idf_object()
                    )
                    if isinstance(source, ChilledWaterSourceGroup):
                        source_objects += source.to_idf_ice_pump_control_object(source_objects)

                    idf.append(*source_objects)
                    created_sources.add(source)
            
            EnergyModel.add_absorption_chiller_outputs(idf)
            
            # HVAC: Ventilation, then load-serving supply equipment.
            for zone in self.zone:
                if zone.uses_energy_recovery_ventilator:
                    EnergyModel.add_supply_system(idf, zone, zone.ventilation)
            
            # HVAC: Supply 
            # This must run after supply systems and zones have been added to the IDF
            for zone in self.conditioned_zones:
                EnergyModel.add_supply_system(idf, zone, zone.supply) 
            RefrigerantSourceGroup.add_operating_limit_controls(idf)
            
        elif mode == "demand":
            demand_names = [
                EnergyModel.add_demand_system(idf, zone)
                for zone in self.conditioned_zones
            ]

            EnergyModel.add_demand_outputs(idf, demand_names)
        
        has_fuel_cell = mode == "use" and any(isinstance(system, FuelCell) for system in self.generators)
        coldwater_temperature = DomesticHotWater.COLD_TEMPERATURE if weather is None or has_fuel_cell else None
        self.add_hotwater_system(
            idf, mode, created_sources,
            coldwater_temperature=coldwater_temperature,
            source_temperatures=source_temperatures,
        )
        
        # unconditioned zones
        if self.unconditioned_zones:
            idf.append(
                IdfObject("Schedule:Constant", ["UNCONDITIONED_HEATING", None, -30]),
                IdfObject("Schedule:Constant", ["UNCONDITIONED_COOLING", None, 50]),
                IdfObject("Schedule:Constant", ["UNCONDITIONED_CONTROL", None, 4]),
                IdfObject("ThermostatSetpoint:DualSetpoint", [
                    "UNCONDITIONED_THERMOSTAT",
                    "UNCONDITIONED_HEATING",
                    "UNCONDITIONED_COOLING",
                ]),
            )

            for zone in self.unconditioned_zones:
                name = f"{zone.name} Ideal Loads Air System"
                inlet = f"{zone.name} Ideal Loads Supply Inlet"
                idf.append(
                    IdfObject("ZoneControl:Thermostat", [
                        f"Thermostat_for_{zone.name}",
                        zone.name,
                        "UNCONDITIONED_CONTROL",
                        "ThermostatSetpoint:DualSetpoint",
                        "UNCONDITIONED_THERMOSTAT",
                    ]),
                    # Same settings as the previous unconditioned template expansion.
                    IdfObject("ZoneHVAC:IdealLoadsAirSystem", [
                        name, "ALLON", inlet, None, None,
                        50.0, 13.0, 0.0156, 0.0077,
                        "NoLimit", None, None,
                        "NoLimit", None, None,
                        None, None,
                        "ConstantSensibleHeatRatio", 0.7, "None",
                        None, None, "None", "NoEconomizer", "None", 0.7, 0.65,
                    ]),
                )

                # Append after ventilation, sharing the existing zone equipment list.
                equipmentlist = idf["ZoneHVAC:EquipmentList"][zone.idf_equipmentlistname]
                index = EquipmentListAppender.count_current_equipments(equipmentlist) + 1
                equipmentlist.update({
                    f"Zone Equipment {index} Object Type": "ZoneHVAC:IdealLoadsAirSystem",
                    f"Zone Equipment {index} Name": name,
                    f"Zone Equipment {index} Cooling Sequence": index,
                    f"Zone Equipment {index} Heating or No-Load Sequence": index,
                })

                connection = idf["ZoneHVAC:EquipmentConnections"][
                    lambda obj: obj["Zone Name"] == zone.name
                ][0]
                PrimaryAirSystemAppender.append_node(
                    idf, connection, "Zone Air Inlet Node or NodeList Name",
                    zone.idf_airinletnodelistname, inlet,
                )
                connection["Zone Return Air Node or NodeList Name"] = f"{zone.name} Return Outlet"       
        
        # generators
        for generator in self.generators:
            if not isinstance(generator, (FuelCell, ElectricStorage)):
                idf.append(*generator.to_idf_object())

        if mode == "use":

            # storage follows PV and wind, before fuel cells
            storage_systems = [
                generator
                for generator in self.generators
                if isinstance(generator, ElectricStorage)
            ]

            if storage_systems:
                storage = ElectricStorage.combine(
                    "ESS_for_Building",
                    storage_systems,
                )
                idf.append(*storage.to_idf_object())

            # fuel cells supply the remaining demand after storage
            fuel_cells = [
                generator
                for generator in self.generators
                if isinstance(generator, FuelCell)
            ]

            for index, fuel_cell in enumerate(fuel_cells):
                demand_meter = None

                if storage_systems:
                    demand_meter = EnergyModel.add_fuel_cell_demand_meter(idf, fuel_cell, fuel_cells[:index])

                idf.append(*fuel_cell.to_idf_object(demand_meter=demand_meter))

            EnergyModel.add_fuel_cell_outputs(idf, fuel_cells)
            EnergyModel.add_generation_utilization_outputs(idf)
            self.add_fuel_cell_hotwater_preheat(idf, fuel_cells)
            self.add_auxiliary_outputs(idf)

            # Gross AC production by generation type, before battery storage.
            # EnergyPlus 26.2: ElectricPowerServiceManager.cc, WindTurbine.cc.
            for name, kind, variable in (
                ("PV", "ElectricLoadCenter:Inverter:Simple", "Inverter AC Output Electricity Energy"),
                ("WIND", "Generator:WindTurbine", "Generator Produced AC Electricity Energy"),
            ):
                meter = f"EPS_{name}_ELECTRICITY"
                fields = [meter, "Generic"]
                for obj in idf[kind]:
                    fields.extend([obj["Name"], variable])
                if len(fields) > 2:
                    idf["Meter:Custom"].append(fields)
                    idf["Output:Table:Monthly"].append([
                        f"EPS_{name}_MONTHLY", 6, meter, "SumOrAverage",
                    ])

            # One monthly saved-energy meter per daylit zone. GRR allocates
            # each zone's avoided lighting to its installed daylighting types.
            for obj in idf["EnergyManagementSystem:OutputVariable"]:
                name = obj["Name"]
                if name.startswith("EPS_DL_") and name.endswith("_Saved Energy"):
                    prefix = name.removesuffix("_Saved Energy")
                    meter = f"{prefix}_SAVED"
                    idf["Meter:Custom"].append([meter, "Generic", "EMS", name])
                    idf["Output:Table:Monthly"].append([
                        f"{prefix}_MONTHLY", 6, meter, "SumOrAverage",
                    ])

        # ISO 13370:2017 Annex F, apply after radiant floor layers and source location.
        if weather is not None:
            self.add_iso_ground_boundary(idf, weather)
        check_idf(idf)

        # Prepare the HVAC design before returning the IDF, not during IDF.run.
        if mode == "use" and weather is not None:
            # Retain Q2's refrigerant-group sizing and composite curves.
            autosizer = EnergyPlusAutosizer(
                idf, (source for source in created_sources if isinstance(source, RefrigerantSourceGroup)),
            )
            idf = autosizer.prepare(
                str(weather.path), ep_dir=ep_dir,
                force=len(self.hotwater) > 1 and bool(len(idf["WaterUse:Equipment"])),
            )
            rotation = EnergyPlusRotation(idf, sizing=autosizer.sizing_data)
            idf = rotation.prepare(str(weather.path), ep_dir=ep_dir)
            for source in created_sources:
                if isinstance(source, RefrigerantSourceGroup):
                    source.apply_part_load_curves(idf, autosizer.sizing_data)
            dispatch = DomesticHotWaterDispatch(idf, self.hotwater, self.zone, autosizer.sizing_data)
            dispatch.run()
            idf.dhw_dispatch_changes = dispatch.changes
            idf.dhw_dispatch_skipped = dispatch.skipped
            if dispatch.skipped:
                warnings.warn(f"DHW dispatch skipped: {dispatch.skipped!r}")
            check_idf(idf)

            idf.autosizing_changes = autosizer.changes
            idf.autosizing_skipped = autosizer.skipped
            idf.autosizing_deferred = autosizer.deferred
            idf.rotation_changes = rotation.changes
            idf.rotation_skipped = rotation.skipped

        return idf
    
    def run(
        self,
        weather: str,
        *,
        mode: Literal["use", "demand"] = "use",
        ep_dir: str | None = None,
        verbose: bool = True,
        n: int = 1,
        as_dataframe:bool=True,
    ) -> EnergyPlusResult:
        
        return self.to_idf(
            mode=mode, weather=EnergyPlusWeather(weather), ep_dir=ep_dir,
        ).run(
            weather,
            ep_dir=ep_dir,
            verbose=verbose,
            n=n,
            as_dataframe=as_dataframe,
        )