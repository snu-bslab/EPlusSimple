
# ------------------------------------------------------------------------ #
#                                  MODULES                                 #
# ------------------------------------------------------------------------ #

# built-in modules
from __future__ import annotations
import os
import re
import csv
import sys
import json
import math
from time     import perf_counter
from types    import SimpleNamespace
from typing   import Literal
from pathlib  import Path
from datetime import datetime
from functools import partial
from concurrent.futures import ThreadPoolExecutor
from copy     import (
    copy    ,
    deepcopy,
)

# third-party modules
from tqdm import tqdm

# local modules
import idragon
from idragon       import dragon
from idragon.utils import (
    validate_range,
    validate_type ,
)
from ..constants import (
    Directory  ,
    Unit       ,
    Site2Source,
    Site2Cost  ,
    Site2CO2   ,
    SpecialTag ,
)
from . import (
    # construction
    Material                ,
    SurfaceConstruction     ,
    OpenConstruction        ,
    VintageConstruction     ,
    CurrentConstruction     ,
    FenestrationConstruction,
    # profile
    Profile           ,
    KoreanUsageProfile,
    # lighting
    LightingSystem,
    Prism,
    LightDuct,
    # hvac
    Fuel,
    RadiantFloor      ,
    ElectricRadiantFloor,
    SourceSystem      ,
    Boiler            ,
    AbsorptionChillerHeater,
    SolarThermalCollector,
    HydronicHeatPump  ,
    DistrictHeating   ,
    DistrictCooling   ,
    HeatStorageSystem ,
    SupplySystem      ,
    AirHandlingUnit   ,
    VentilationSystem ,
    GeneratorSystem   ,
    PhotoVoltaicSystem,
    FuelCellSystem    ,
    Loop              ,
    HotWaterLoop      ,
    # shape
    Surface                 ,
    Window                  ,
    SurfaceBoundaryCondition,
    SurfaceType             ,
    Zone                    ,
)
from ..utils import (
    excel2grjson,
    get_system_info,
    record_elapsed,
)
from ..constants import (
    PackageInfo
)

# ---------------------------------------------------------------------------- #
#                                   VARIABLES                                  #
# ---------------------------------------------------------------------------- #

with open(Directory.WEATHER_META_DIR / "행정구역별기상데이터.csv", encoding="utf-8-sig", newline="") as file:
    ADDR_WEATHER_TABLE = {row["행정구역명"]: row for row in csv.DictReader(file)}
    
with open(Directory.WEATHER_META_DIR / "기후지역.csv", encoding="utf-8-sig", newline="") as file:
    CLIMATE_TABLE = {
        row["행정구역명"]: {key: value for key, value in row.items() if key.isdigit()}
        for row in csv.DictReader(file)
    }

# ---------------------------------------------------------------------------- #
#                                  EXCEPTIONS                                  #
# ---------------------------------------------------------------------------- #

class InvalidAddressError(Exception):
    pass

class EnergyPlusError(Exception):
    
    def __init__(self, err:list[dict]):
        
        if err is not None:
            err_message = "===EnergyPlusError===\n" +\
                "\n".join((row["title"] for row in err if row["type"] in ("Severe", "Fatal")))
        else:
            err_message = "EP ERROR파일조차 생성되지 않음."
                      
        super().__init__(err_message)
        

# ---------------------------------------------------------------------------- #
#                             GRIM SIMULATOR MODEL                             #
# ---------------------------------------------------------------------------- #

def address_to_weather(
    address:str     ,
    vintage:datetime,
    ) -> tuple[str, str, str]:
    
    if address not in ADDR_WEATHER_TABLE:
        raise InvalidAddressError(
            f"Unknown region name: '{address}'. "
            "Use an exact region name from the address database."
        )

    sigungu_info = ADDR_WEATHER_TABLE[address]
    
    terrain = sigungu_info["terrain"]
    weather_location = sigungu_info["기상지역명"]
    weather_filepath = Directory.WEATHER_DATA_DIR /  sigungu_info["EPW파일명"]
    
    vintage_climate = CLIMATE_TABLE[address][max(datestr for datestr in CLIMATE_TABLE[address] if datestr <= vintage.strftime(r"%Y%m%d"))]
    current_climate = CLIMATE_TABLE[address][max(datestr for datestr in CLIMATE_TABLE[address] if datestr <= datetime.now().strftime(r"%Y%m%d"))]
    
    return terrain, vintage_climate, current_climate, weather_location, weather_filepath


class GreenRetrofitModel:
    
    def __init__(self,
        name      :str,
        address   :str,
        vintage   :list[int]|datetime,
        is_multifamily_housing:bool,
        north_axis:int|float,
        zone      :list[Zone]=None,
        generators:list[GeneratorSystem]=None,
        hotwater  :list[HotWaterLoop]=None,
        ) -> None:

        # user properties
        self.name = name

        # fundamental properties
        self.vintage = vintage
        self.is_multifamily_housing = is_multifamily_housing
        self.address = address
        self.north_axis = north_axis

        # child objects
        self.zone = [] if zone is None else zone
        self.generators = [] if generators is None else generators
        self.hotwater = [] if hotwater is None else hotwater

        # initialization
        self.__source_system = []
    
    """ address related
    """
    
    @property
    def address(self) -> str:
        return self.__address
    
    @address.setter
    def address(self, value:str) -> None:
        
        terrain, vintage_climate, current_climate, weather_location, weather_filepath = address_to_weather(value, self.vintage)
        
        self.__terrain = terrain
        self.__vintage_climate = vintage_climate
        self.__current_climate = current_climate
        self.__weather = weather_location
        self.__weather_filepath = weather_filepath
        self.__address = value       
        
        return
    
    @property
    def vintage_climate(self) -> str:
        return self.__vintage_climate
    
    @property
    def current_climate(self) -> str:
        return self.__current_climate
    
    @property
    def terrain(self) -> str:
        return self.__terrain
    
    @property
    def weather(self) -> str:
        return self.__weather
    
    @property
    def weather_filepath(self) -> str:
        return self.__weather_filepath
    
    """ other fundamental properties
    """
    
    @property
    def vintage(self) -> datetime:
        return self.__vintage
    
    @vintage.setter
    def vintage(self, value: datetime|list[int]) -> None:
        
        if not isinstance(value, datetime):
            try:
                value = datetime(*tuple(value))
            except:
                raise ValueError(
                    f"Cannot convert {value} to datetime."
                )
                
        self.__vintage = value
        
    @property
    def north_axis(self) -> int|float:
        return self.__north_axis
    
    @north_axis.setter
    @validate_range(min=math.nextafter(-360,math.inf), max=math.nextafter(360,-math.inf))
    @validate_type(int, float)
    def north_axis(self, value: int|float) -> None:
        self.__north_axis = value
        
    """ additional properties
    """
        
    @property
    def source_system(self) -> list[SourceSystem]:

        sources = {
            source.ID: source
            for loop in self.get_unique_loops().values()
            for source in loop.systems
        }

        unique_sources = list(sources.values())

        return self.__source_system + unique_sources
    
    @property
    def area(self) -> float:
        return sum(zone.get_area(self) for zone in self.zone)
    
    def _get_open_connected_zones(self, zones:list[Zone]) -> set[Zone]:

        # Only reporting-area classification; do not change zone HVAC assignments.
        # Open floors/ceilings connect vertical voids; open walls do not extend area.
        # GRM stores an interzone surface on one side, so connect both directions.
        adjacency = {zone: set() for zone in self.zone}
        for zone in self.zone:
            for surface in zone.surface:
                if (
                    surface.boundary == SurfaceBoundaryCondition.ZONE
                    and surface.type in (SurfaceType.FLOOR, SurfaceType.CEILING)
                    and surface.construction is OpenConstruction()
                    and surface.adjacent_zone in adjacency
                ):
                    adjacency[zone].add(surface.adjacent_zone)
                    adjacency[surface.adjacent_zone].add(zone)

        # Traverse all reachable zones, including chains and cycles.
        connected = set(zones)
        pending = list(zones)
        while pending:
            for adjacent in adjacency[pending.pop()] - connected:
                connected.add(adjacent)
                pending.append(adjacent)

        return connected

    @property
    def conditioned_area(self) -> float:
        zones = self._get_open_connected_zones(self.conditioned_zones)
        return sum(zone.get_area(self) for zone in self.zone if zone in zones)

    @property
    def unconditioned_area(self) -> float:
        zones = self._get_open_connected_zones(self.conditioned_zones)
        return sum(zone.get_area(self) for zone in self.zone if zone not in zones)

    @property
    def heating_area(self) -> float:
        zones = self._get_open_connected_zones([zone for zone in self.zone if zone.is_heatable])
        return sum(zone.get_area(self) for zone in self.zone if zone in zones)

    @property
    def cooling_area(self) -> float:
        zones = self._get_open_connected_zones([zone for zone in self.zone if zone.is_coolable])
        return sum(zone.get_area(self) for zone in self.zone if zone in zones)
    
    @property
    def lighting_area(self) -> float:
        return sum(zone.get_area(self) for zone in self.zone if zone.get_lighting_density(self) > 0)
    
    @property
    def hotwater_area(self) -> float:
        return sum(zone.get_area(self) for zone in self.zone if zone.profile.domestic_hotwater is not None and zone.profile.domestic_hotwater > 0)
    
    @property
    def generation_area(self) -> float:
        zones = self._get_open_connected_zones(self.conditioned_zones)
        return sum(
            zone.get_area(self)
            for zone in self.zone
            if any([
                zone in zones,
                zone.get_lighting_density(self) > 0,
                zone.profile.domestic_hotwater is not None and zone.profile.domestic_hotwater > 0,
            ])
        )
        
    @property
    def enduse_areas(self) -> dict[str, float]:
        zones = self.zone
        areas = {zone: zone.get_area(self) for zone in zones}

        zones_by_use = {
            "heating": [zone for zone in zones if zone.is_heatable],
            "cooling": [zone for zone in zones if zone.is_coolable],
            "hotwater": [zone for zone in zones if (zone.profile.domestic_hotwater or 0) > 0],
            "lighting": [zone for zone in zones if zone.get_lighting_density(self) > 0],
            "equipment": [zone for zone in zones if (zone.profile.equipment or 0) > 0],
            "circulation": [
                zone for zone in zones
                if zone.ventilation_systems
                or any(isinstance(system, AirHandlingUnit) for system in zone.supply_systems)
            ],
        }
        zones_by_use["generation"] = (
            zones_by_use["heating"] + zones_by_use["cooling"]
            + zones_by_use["hotwater"] + zones_by_use["lighting"]
        )

        result = {"total": sum(areas.values())}
        for use, assigned in zones_by_use.items():
            connected = self._get_open_connected_zones(assigned)
            for zone in assigned:
                if areas[zone] == 0 and not any(
                    areas[adjacent] > 0
                    for adjacent in self._get_open_connected_zones([zone])
                ):
                    raise ValueError(
                        f"Zone {zone.ID} has no physical floor area for {use} "
                        "in its open-connected space."
                    )
            result[use] = sum(areas[zone] for zone in zones if zone in connected)

        result["generation"] = result["generation"] or result["total"]
        return result
    
    @property
    def exteriorwalls(self) -> list[Surface]:
        return [
            surf for surf in sum([zone.surface for zone in self.zone], start=[])
            if (surf.boundary == SurfaceBoundaryCondition.OUTDOOR) and (surf.type == SurfaceType.WALL)
        ]
        
    @property
    def exteriorroofs(self) -> list[Surface]:
        return [
            surf for surf in sum([zone.surface for zone in self.zone], start=[])
            if (surf.boundary == SurfaceBoundaryCondition.OUTDOOR) and (surf.type == SurfaceType.CEILING)
        ]
    
    @property
    def exteriorfloors(self) -> list[Surface]:
        return [
            surf for surf in sum([zone.surface for zone in self.zone], start=[])
            if (surf.boundary == SurfaceBoundaryCondition.OUTDOOR or surf.boundary == SurfaceBoundaryCondition.GROUND) and (surf.type == SurfaceType.FLOOR)
        ]
        
    @property
    def exteriorwindows(self) -> list[Window]:
        return [
            fene for fene
            in sum([wall.fenestrations for wall in self.exteriorwalls], start=[])
            if isinstance(fene, Window)
        ]
    
    @property
    def conditioned_zones(self) -> list[Zone]:
        return [zone for zone in self.zone if zone.is_conditioned]
    
    @property
    def unconditioned_zones(self) -> list[Zone]:
        return [zone for zone in self.zone if not zone.is_conditioned]
    
    @property
    def averaged_exteriorwall_Uvalue(self) -> float:
        
        areasum = 0
        UAsum   = 0
        for wall in self.exteriorwalls:
            
            if wall.construction is OpenConstruction():
                continue
            areasum += wall.area
            
            if wall.construction is VintageConstruction():
                UAsum += wall.area * SurfaceConstruction.get_regulated_construction(
                    self.vintage    ,
                    wall.type    ,
                    wall.boundary,
                    self.vintage_climate    ,
                    is_multifamily_housing=self.is_multifamily_housing,
                ).get_U()
                
            elif wall.construction is CurrentConstruction():
                UAsum += wall.area * SurfaceConstruction.get_regulated_construction(
                    datetime.now()   ,
                    wall.type    ,
                    wall.boundary,
                    self.current_climate    ,
                    is_multifamily_housing=self.is_multifamily_housing,
                ).get_U()
                
            else:
                UAsum += wall.area * wall.construction.get_U()
        
        if areasum > 0:
            return UAsum / areasum
        else:
            return 0
    
    @property
    def averaged_exteriorroof_Uvalue(self) -> float:
        
        areasum = 0
        UAsum   = 0
        
        for roof in self.exteriorroofs:
            areasum += roof.area
            
            if roof.construction is VintageConstruction():
                UAsum += roof.area * SurfaceConstruction.get_regulated_construction(
                    self.vintage    ,
                    roof.type    ,
                    roof.boundary,
                    self.vintage_climate    ,
                    is_multifamily_housing=self.is_multifamily_housing,
                ).get_U()
                
            elif roof.construction is CurrentConstruction():
                UAsum += roof.area * SurfaceConstruction.get_regulated_construction(
                    datetime.now()   ,
                    roof.type    ,
                    roof.boundary,
                    self.current_climate    ,
                    is_multifamily_housing=self.is_multifamily_housing,
                ).get_U()
                
            else:
                UAsum += roof.area * roof.construction.get_U()
        
        if areasum > 0:
            return UAsum / areasum
        else:
            return 0
    
    @property
    def averaged_exteriorfloor_Uvalue(self) -> float:
        
        areasum = 0
        UAsum   = 0
        
        for floor in self.exteriorfloors:
            areasum += floor.area
            
            if floor.construction is VintageConstruction():
                UAsum += floor.area * SurfaceConstruction.get_regulated_construction(
                    self.vintage    ,
                    floor.type    ,
                    floor.boundary,
                    self.vintage_climate    ,
                    is_multifamily_housing=self.is_multifamily_housing,
                ).get_U()
                
            elif floor.construction is CurrentConstruction():
                UAsum += floor.area * SurfaceConstruction.get_regulated_construction(
                    datetime.now()    ,
                    floor.type    ,
                    floor.boundary,
                    self.current_climate    ,
                    is_multifamily_housing=self.is_multifamily_housing,
                ).get_U()
                
            else:
                UAsum += floor.area * floor.construction.get_U()
        
        if areasum > 0:
            return UAsum / areasum
        else:
            return 0
    
    @property
    def averaged_window_Uvalue(self) -> float:
        
        areasum = 0
        UAsum   = 0
        
        for win in self.exteriorwindows:
            areasum += win.area
            UAsum   += win.area * win.construction.u
        
        if areasum > 0:
            return UAsum / areasum
        else:
            return 0
        
    @property
    def averaged_lightdensity(self) -> float:
        
        areasum = 0
        lightdensity_areasum = 0
        
        for zone in self.zone:
            zone_area = zone.get_area(self)
            areasum += zone_area
            lightdensity_areasum += zone.get_lighting_density(self) * zone.get_area(self, include_open=True)
        
        if areasum > 0:
            return lightdensity_areasum / areasum
        else:
            return 0

    @property
    def averaged_operational_hours(self) -> float|None:
        
        areasum = 0
        hours_areasum = 0
        for zone in self.zone:
            zone_area = zone.get_area(self)
            areasum += zone_area
            hours_areasum += zone.profile.occupied_hours * zone_area
        
        if areasum > 0:
            return hours_areasum / areasum
        else:
            return None
    
    @property
    def averaged_conditioned_zone_heating_setpoint(self) -> float|None:

        # Setpoint statistics use only zones with actual heating equipment.
        zones = [zone for zone in self.zone if zone.is_heatable]
        areasum = sum(zone.get_area(self, include_open=True) for zone in zones)
        if areasum > 0:
            return sum(
                zone.profile.heating_setpoint * zone.get_area(self, include_open=True)
                for zone in zones
            ) / areasum
        else:
            return None

    @property
    def averaged_conditioned_zone_cooling_setpoint(self) -> float|None:

        # Setpoint statistics use only zones with actual cooling equipment.
        zones = [zone for zone in self.zone if zone.is_coolable]
        areasum = sum(zone.get_area(self, include_open=True) for zone in zones)
        if areasum > 0:
            return sum(
                zone.profile.cooling_setpoint * zone.get_area(self, include_open=True)
                for zone in zones
            ) / areasum
        else:
            return None

    @property
    def averaged_infiltration(self) -> float:
        
        volsum = 0
        infiltration_volsum = 0
        
        for zone in self.zone:
            zone_volume = zone.get_area(self, include_open=True) * zone.height
            volsum += zone_volume
            infiltration_volsum += zone.infiltration * zone_volume
        
        if volsum > 0:
            return infiltration_volsum / volsum
        else:
            return 0
        
    """ useful methods (unique components)
    """
    
    def get_unique_fenestration_constructions(self) -> dict[str, FenestrationConstruction]:
        
        return {
            k: v
            for zone in self.zone
            for k, v in zone.get_unique_fenestration_constructions().items()
        }
    
    def get_unique_surface_constructions(self) -> dict[str, SurfaceConstruction]:
        
        return {
            k:v
            for zone in self.zone
            for k,v in zone.get_unique_surface_constructions().items()
        }
        
    def get_unique_materials(self) -> dict[str, Material]:
        
        return {
            k:v
            for construction in self.get_unique_surface_constructions().values()
            for k,v in construction.get_unique_materials().items()
        }
        
    def get_unique_profiles(self) -> dict[str, Profile]:
        
        return {
            zone.profile.ID: zone.profile
            for zone in self.zone
        }
    
    def get_unique_loops(self) -> dict[str, Loop]:

        loops = {
            supply.source.ID: supply.source
            for zone in self.zone
            for supply in zone.supply_systems
            if isinstance(supply.source, Loop)
        }
        loops.update({loop.ID: loop for loop in self.hotwater})
        
        return loops
        
    def get_unique_sources(self) -> dict[str, SourceSystem]:
        
        return {
            source.ID: source
            for loop in self.get_unique_loops().values()
            for source in loop.systems
        }
    
    """ model in-out
    """
    
    @classmethod
    def from_grjson(cls, filepath:str) -> GreenRetrofitModel:
        
        # read the json file
        with open(filepath, encoding="UTF-8") as f:
            input = json.load(f, object_hook=lambda d: SimpleNamespace(**d))

        # construction
        material_dict = {
            material_input.id: Material.from_json(material_input)
            for material_input in input.resources.materials
        }
        surface_construction_dict = {
            construction_input.id: SurfaceConstruction.from_json(construction_input, material_dict)
            for construction_input in input.resources.surface_constructions
        }
        fenestration_construction_dict = {
            fenestration_input.id: FenestrationConstruction.from_json(fenestration_input)
            for fenestration_input in input.resources.fenestration_constructions
        }
                
        # profile
        profile_dict = {
            profile_input.id: KoreanUsageProfile.from_json(profile_input)
            for profile_input in input.resources.profiles
        }
        
        # lighting
        lighting_system_dict = {}
        for sys_type, sys_list in vars(input.resources.lighting_systems).items():
            if sys_type not in LightingSystem.TYPE_MAPPER or not isinstance(sys_list, list):
                raise ValueError(f"Invalid lighting system group: {sys_type}.")
            for sys_item in sys_list:
                sys_id = getattr(sys_item, "id", None)
                if not isinstance(sys_id, str) or not sys_id or sys_id in lighting_system_dict:
                    raise ValueError(f"Invalid or duplicate lighting system ID: {sys_id}.")
                try:
                    lighting_system_dict[sys_id] = LightingSystem.TYPE_MAPPER[sys_type].from_json(sys_item)
                except (AttributeError, TypeError, ValueError) as err:
                    raise ValueError(f"Invalid {sys_type} {sys_id}: {err}") from err

        # system
        source_system_dict = {
            sys_item.id: SourceSystem.TYPE_MAPPER[sys_type].from_json(sys_item)
            for sys_type, sys_list in vars(input.resources.source_systems).items()
            for sys_item in sys_list
        }
        storage_system_dict = {
            sys_item.id: HeatStorageSystem.TYPE_MAPPER[storage_type].from_json(sys_item)
            for storage_type, storage_list in vars(input.resources.heat_storage_systems).items()
            for sys_item in storage_list
        }
        loop_dict = {
            loop_item.id: (Loop.TYPE_MAPPER[loop_type].from_json(loop_item, source_system_dict, storage_system_dict)
            if loop_type == "chilled_water"
            else Loop.TYPE_MAPPER[loop_type].from_json(loop_item, source_system_dict))
            for loop_type, loop_list in vars(input.resources.loops).items()
            for loop_item in loop_list
        }
        supply_system_dict = {
            sys_item.id: SupplySystem.TYPE_MAPPER[sys_type].from_json(sys_item, loop_dict)
            for sys_type, sys_list in vars(input.resources.supply_systems).items()
            for sys_item in sys_list
        }
        ventilation_system_dict = {
            ventilation_input.id: VentilationSystem.from_json(ventilation_input)
            for ventilation_input in input.resources.ventilation_systems.energy_recovery_ventilator
        }
        generator_system_dict = {
            sys_item.id: GeneratorSystem.TYPE_MAPPER[sys_type].from_json(sys_item)
            for sys_type, sys_list in vars(input.resources.generation_systems).items()
            for sys_item in sys_list
        }
        
        # create a GreenRetrofitModel
        grm = cls(
            input.building.name,
            input.building.address,
            input.building.vintage,
            input.building.is_multifamily_housing,
            input.building.north_axis,
        )
        
        # zone
        grm.zone = [
            Zone.from_json(
                zone_input                    ,
                surface_construction_dict     ,
                fenestration_construction_dict,
                profile_dict                  ,
                supply_system_dict            ,
                ventilation_system_dict       ,
                lighting_system_dict          ,
            )
            for floor_input in input.building.floors
            for zone_input  in floor_input.zones
        ]
        
        # generators
        grm.generators = [
            generator_system_dict[assignment.id]
            for assignment in input.building.generation_system_assignments
            for _ in range(assignment.count)
        ]
        
        # hot-water systems
        for loop_id in dict.fromkeys(input.building.hotwater_loop_ids):
            loop = loop_dict[loop_id]
            if not isinstance(loop, HotWaterLoop) or not loop.systems:
                raise ValueError(f"Expected a hot water loop with at least one source: {loop_id}")
            grm.hotwater.append(loop)
        
        # assign adjacent-zone references
        zone_dict = {zone.ID: zone for zone in grm.zone}
        surf_dict = {surf.ID: surf for zone in grm.zone for surf in zone.surface}
        for floor_input in input.building.floors:
            for zone_input in floor_input.zones:
                for surf_input in zone_input.surfaces:
                    if surf_input.boundary_condition == "zone":
                        surf_dict[surf_input.id].adjacent_zone = zone_dict[surf_input.adjacent_zone_id]
        
        return grm
    
    @classmethod
    def from_excel(cls, filepath:str) -> GreenRetrofitModel:
        
        _, json_path = excel2grjson(filepath)
        
        try:
            grm = cls.from_grjson(json_path)
            
        finally:
            os.remove(json_path)
        
        return grm
    
    def _dragonize_surface(self,
        surface_construction_dict     :dict[str, dragon.Construction],
        fenestration_construction_dict:dict
        ) -> dict[str, list[dragon.Surface]]:
        
        # collect surfaces
        # Exterior open walls remain in the GRM for the opening ratio, but
        # Construction:AirBoundary is only valid at interior zone boundaries.
        # https://bigladdersoftware.com/epx/docs/26-2/input-output-reference/group-surface-construction-elements.html
        MIN_WALL_WIDTH = 0.01  # m
        surfaces_by_zone = {}
        for zone in self.zone:
            surfaces = []
            for srf in zone.surface:
                if (
                    srf.boundary == SurfaceBoundaryCondition.OUTDOOR
                    and srf.construction is OpenConstruction()
                ):
                    if srf.type != SurfaceType.WALL or srf.fenestrations:
                        raise ValueError(
                            f"Exterior open surface '{srf.ID}' must be a wall without fenestrations."
                        )
                    continue
                if (
                    srf.type == SurfaceType.WALL
                    and srf.construction is not OpenConstruction()
                    and srf.area < MIN_WALL_WIDTH * max(
                        zone.height,
                        srf.adjacent_zone.height if srf.adjacent_zone is not None else zone.height,
                    )
                ):
                    continue
                surfaces.append(copy(srf))
            surfaces_by_zone[zone.ID] = surfaces
        surface_dict = {
            surface.ID: surface
            for surface in sum(surfaces_by_zone.values(), start=[])
        }
        radiant_floor_list = sum([
            [surf.ID for surf in surfaces_by_zone[zone.ID] if surf.type == SurfaceType.FLOOR]
            for zone in self.zone
            if any(isinstance(sys, RadiantFloor|ElectricRadiantFloor) for sys in zone.supply_systems)
        ], start=[])
        
        # resolve vintage based constructions
        default_innerwall_construction = SurfaceConstruction(
            f"{SpecialTag.SPECIAL}DefaultInnerWallConstruction",
            Material.get_DB("gypsumboard"), 0.0125, 
            Material.get_DB("glasswool")  , 0.0500,
            Material.get_DB("gypsumboard"), 0.0125,
        )
        dragonized_default_innerwall_construction = default_innerwall_construction.to_dragon()
        for surface in surface_dict.values():
            
            if surface.construction is VintageConstruction():
                # interior wall
                if (surface.type == SurfaceType.WALL) and (surface.boundary == SurfaceBoundaryCondition.ZONE):
                    surface.construction = default_innerwall_construction
                    surface_construction_dict[dragonized_default_innerwall_construction.name] = dragonized_default_innerwall_construction
                
                # exterior wall / roof / floor
                else:            
                    regulated_construction = SurfaceConstruction.get_regulated_construction(
                        self.vintage    ,
                        surface.type    ,
                        surface.boundary,
                        self.vintage_climate    ,
                        is_radiant_floor      =(surface.ID in radiant_floor_list),
                        is_multifamily_housing=self.is_multifamily_housing,
                    )
                    surface.construction = regulated_construction
                    
                    dragonized_construction = regulated_construction.to_dragon()
                    surface_construction_dict[dragonized_construction.name] = dragonized_construction
            
            elif surface.construction is CurrentConstruction():
                # interior wall
                if (surface.type == SurfaceType.WALL) and (surface.boundary == SurfaceBoundaryCondition.ZONE):
                    surface.construction = default_innerwall_construction
                    surface_construction_dict[dragonized_default_innerwall_construction.name] = dragonized_default_innerwall_construction
                
                # exterior wall / roof / floor
                else:            
                    regulated_construction = SurfaceConstruction.get_regulated_construction(
                        datetime.now(),
                        surface.type    ,
                        surface.boundary,
                        self.current_climate    ,
                        is_radiant_floor      =(surface.ID in radiant_floor_list),
                        is_multifamily_housing=self.is_multifamily_housing,
                    )
                    surface.construction = regulated_construction
                    
                    dragonized_construction = regulated_construction.to_dragon()
                    surface_construction_dict[dragonized_construction.name] = dragonized_construction
            
            elif (surface.construction is not OpenConstruction()) and (surface.construction.vintage_layer_position is not None):

                original = surface.construction
                position = original.vintage_layer_position

                # 1. 기본 구조체 선택
                if (surface.type == SurfaceType.WALL and surface.boundary == SurfaceBoundaryCondition.ZONE):
                    # 내벽: 기존 기본 내벽 구조체 사용
                    base = default_innerwall_construction

                else:
                    # 그 외: 기존 unknown 처리와 동일한 조건으로 규정 구조체 조회
                    base = SurfaceConstruction.get_regulated_construction(
                        self.vintage,
                        surface.type,
                        surface.boundary,
                        self.vintage_climate,
                        is_radiant_floor=(surface.ID in radiant_floor_list),
                        is_multifamily_housing=self.is_multifamily_housing,
                    )

                # 2. 기본 구조체와 사용자층 결합
                layers = (
                    original.layers + base.layers
                    if position == "inside"
                    else base.layers + original.layers
                )

                combined = SurfaceConstruction(
                    original.name,
                    *[value for layer in layers for value in layer],
                    ID=f"{original.ID}:with_regulation:for:{surface.ID}",
                )

                # 3. 해당 surface에 배정하고 dragon 구조체 등록
                surface.construction = combined
                surface_construction_dict[combined.ID] = combined.to_dragon()             
            
        # duplicate surfaces by adjacency
        adjacent_pair       = dict()
        copied_surface_dict = dict()
        for surface in surface_dict.values():
            if surface.boundary == SurfaceBoundaryCondition.ZONE:
                
                adjacent_surface = surface.flip()
                    
                surfaces_by_zone[surface.adjacent_zone.ID].append(adjacent_surface)
                copied_surface_dict[adjacent_surface.ID] = adjacent_surface
                adjacent_pair[surface.ID] = adjacent_surface.ID
                
                reversed_construction = surface.construction.reversed()
                adjacent_surface.construction = reversed_construction
                
                dragonized_construction = reversed_construction.to_dragon()
                surface_construction_dict[dragonized_construction.name] = dragonized_construction
        surface_dict |= copied_surface_dict
        
        # create special constructions for cool roofs
        # allocation of the cool-roof construction is handled in Surface.to_dragon
        for surface in surface_dict.values():
            if surface.reflectance is not None:
                
                # get original construction
                original_construction = surface_construction_dict[surface.construction.ID]
                
                # create a cool-roof layer (outside layer)
                coolroof_layer = dragon.Layer(
                    f"{SpecialTag.COOLROOF}{original_construction.layers[0].name}:{surface.reflectance}",
                    dragon.Material(
                        f"{SpecialTag.COOLROOF}{original_construction.layers[0].material.name}:{surface.reflectance}",
                        original_construction.layers[0].material.conductivity,
                        original_construction.layers[0].material.density,
                        original_construction.layers[0].material.specific_heat,
                        solar_absorptance  =1 - surface.reflectance,
                        thermal_absorptance=original_construction.layers[0].material.thermal_absorptance,
                    ),
                    original_construction.layers[0].thickness
                )
                
                # create a cool-roof construction and save it to the dictionary
                coolroof_construction = dragon.Construction(
                    f"{SpecialTag.COOLROOF}{original_construction.name}_for_{surface.ID}",
                    coolroof_layer, *original_construction.layers[1:]
                )
                surface_construction_dict[coolroof_construction.name] = coolroof_construction
        
        # dragonize
        dragonized_surfaces_by_zone = {
            zone_id: [
                v.to_dragon(
                    zone.height,
                    surface_construction_dict     ,
                    fenestration_construction_dict,
                )
                for v in surface_list
            ]
            for zone, (zone_id, surface_list) in zip(self.zone, surfaces_by_zone.items())
        }
        
        # allocate adjacent surfaces
        dragonized_surface_dict = {
            surface.name: surface
            for surface in sum(dragonized_surfaces_by_zone.values(), start=[])
        }
        for ID in adjacent_pair.keys():
            dragonized_surface_dict[ID].boundary = dragonized_surface_dict[adjacent_pair[ID]]
        
        return dragonized_surfaces_by_zone
    
    def to_dragon(self):
        
        # construction
        material_dict = {
            k: v.to_dragon()
            for k,v in self.get_unique_materials().items()
        }
        surface_construction_dict = {
            k: v.to_dragon(material_dict=material_dict)
            for k, v in self.get_unique_surface_constructions().items()
            if (isinstance(v, SurfaceConstruction) and v.vintage_layer_position is None) or isinstance(v, OpenConstruction)
        }
        fenestration_construction_dict = {
            k: v.to_dragon()
            for k, v in self.get_unique_fenestration_constructions().items()
        }
        
        # profile
        profile_dict = {
            k: v.to_dragon()
            for k, v in self.get_unique_profiles().items()
        }
        
        # surface
        dragonized_surfaces = self._dragonize_surface(
            surface_construction_dict     ,
            fenestration_construction_dict,
        )
        
        # source / supply system
        source_dict = {source_id: source.to_dragon()          for source_id, source in self.get_unique_sources().items()}
        loop_dict   = {loop_id  : loop.to_dragon(source_dict) for loop_id  , loop   in self.get_unique_loops().items()  }
        supply_dict = {supply.ID: supply.to_dragon(loop_dict) for zone in self.zone for supply in zone.supply_systems   }
        
        zone_supply_dict = {}
        for zone in self.zone:
            systems = [supply_dict[system.ID] for system in zone.supply_systems]
            zone_supply_dict[zone.ID] = (dragon.SupplyGroup(systems) if systems else None)
        
        # ventilation system
        ventilator_dict = {zone.ID: None for zone in self.zone}
        for zone in self.zone:
            if len(zone.ventilation_systems) > 0:
                
                # estimate airflow rates
                notnone_airflowrate_ventilators = [vent_sys for vent_sys in zone.ventilation_systems if vent_sys.airflow_rate is not None]
                if len(notnone_airflowrate_ventilators) == 0:
                    default_airflowrate = 1
                else:
                    default_airflowrate = sum(vent_sys.airflow_rate for vent_sys in notnone_airflowrate_ventilators) / len(notnone_airflowrate_ventilators)
                airflowrate_or_default = lambda vent_sys: vent_sys.airflow_rate if vent_sys.airflow_rate is not None else default_airflowrate
                
                # define dragon ventilator with weighted average efficiency
                total_airflow = sum(airflowrate_or_default(vent_sys) for vent_sys in zone.ventilation_systems)
                ventilator_dict[zone.ID] = dragon.EnergyRecoveryVentilator(
                    f"ERV_for_{zone.ID}",
                    sum(vent_sys.heating_efficiency * airflowrate_or_default(vent_sys) for vent_sys in zone.ventilation_systems) / total_airflow,
                    sum(vent_sys.cooling_efficiency * airflowrate_or_default(vent_sys) for vent_sys in zone.ventilation_systems) / total_airflow,
                    airflow_rate=total_airflow if len(notnone_airflowrate_ventilators) == len(zone.ventilation_systems) else None,
                )       
        
        # photovoltaic system
        # generators
        generator_list = []
        pv_dict = {}

        for index, generator in enumerate(self.generators):

            if isinstance(generator, PhotoVoltaicSystem) and generator.ID in pv_dict:
                pv_dict[generator.ID].area += generator.area
                continue

            dragon_generator = generator.to_dragon()

            if isinstance(generator, PhotoVoltaicSystem):
                pv_dict[generator.ID] = dragon_generator
            else:
                dragon_generator.name += f":{index}"

            generator_list.append(dragon_generator)
        
        # model
        em = idragon.EnergyModel(
            self.name,
            self.north_axis,
            self.terrain,
            [
                dragon.Zone(
                    zone.ID,
                    dragonized_surfaces[zone.ID],
                    profile_dict[zone.profile.ID],
                    zone.get_infiltration_ach(self),
                    zone.get_lighting_density(self),
                    zone_supply_dict[zone.ID],
                    ventilator_dict[zone.ID],
                    effective_daylight_area=zone.effective_daylight_area,
                )
                for zone in self.zone
            ],
            generators=generator_list,
            hotwater=[loop_dict[loop.ID] for loop in self.hotwater],
        )

        return em
    
    def to_idf(self,
        mode:Literal["use","demand"]="use",
        *,
        epw_path:str|Path|None=None,
        ) -> idragon.IDF:

        em  = self.to_dragon()
        weather = dragon.EnergyPlusWeather(epw_path) if epw_path is not None else None
        idf = em.to_idf(mode=mode, weather=weather)
        
        return idf
        
    """ run
    """
    
    def run(self, calculate_demand:bool=True, *, n:int=2) -> GreenRetrofitResult:

        if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= 12:
            raise ValueError("n must be an integer between 1 and 12.")

        start = perf_counter()
        times = {"demand_conversion": None, "demand_run": None}

        em = self.to_dragon()
        epw_path = str(self.weather_filepath)
        weather = dragon.EnergyPlusWeather(epw_path)

        # Create the IDF on the main thread. The demand simulation can run
        # while the use IDF is converted and its sizing-only simulations
        # execute, leaving one process for sizing within the n-process budget.
        if calculate_demand:
            tqdm.write("[Demand] Started", file=sys.stderr)
            t = perf_counter()
            idf_demand = em.to_idf(mode="demand", weather=weather)
            times["demand_conversion"] = perf_counter() - t
            if n == 1:
                t = perf_counter()
                result_demand = idf_demand.run(epw_path, n=1, as_dataframe=False)
                times["demand_run"] = perf_counter() - t
                tqdm.write("[Demand] Completed", file=sys.stderr)
                tqdm.write("[Sizing] Started", file=sys.stderr)
                t = perf_counter()
                idf_use = em.to_idf(mode="use", weather=weather)
                times["use_conversion"] = perf_counter() - t
                tqdm.write("[Sizing] Completed", file=sys.stderr)
            else:
                with ThreadPoolExecutor(max_workers=1) as executor:
                    t = perf_counter()
                    demand = executor.submit(idf_demand.run, epw_path, n=n-1, as_dataframe=False)
                    demand.add_done_callback(partial(record_elapsed, times, "demand_run", t))
                    demand.add_done_callback(lambda future: tqdm.write(
                        "[Demand] Failed" if future.cancelled() or future.exception() is not None
                        else "[Demand] Completed", file=sys.stderr,
                    ))
                    tqdm.write("[Sizing] Started", file=sys.stderr)
                    t = perf_counter()
                    idf_use = em.to_idf(mode="use", weather=weather)
                    times["use_conversion"] = perf_counter() - t
                    tqdm.write("[Sizing] Completed", file=sys.stderr)
                    result_demand = demand.result()
        else:
            result_demand = None
            tqdm.write("[Sizing] Started", file=sys.stderr)
            t = perf_counter()
            idf_use = em.to_idf(mode="use", weather=weather)
            times["use_conversion"] = perf_counter() - t
            tqdm.write("[Sizing] Completed", file=sys.stderr)

        tqdm.write("[Use] Started", file=sys.stderr)
        t = perf_counter()
        result_use = idf_use.run(epw_path, n=n, as_dataframe=False)
        times["use_run"] = perf_counter() - t
        tqdm.write("[Use] Completed", file=sys.stderr)
        times["total"] = perf_counter() - start

        return GreenRetrofitResult(
            self  ,
            result_demand,
            result_use   ,
            meta={
                "time": {k: round(v, 3) if v is not None else None for k,v in times.items()},
                "system": {**get_system_info(), "num_workers": n},
            },
        )
        
    """ representation
    """
    
    def __repr__(self) -> str:
        return f"<GreenRetrofitModel {self.name} at {hex(id(self))}>"
    
    def __str__(self) -> str:
        return f"GreenRetrofitModel '{self.name}' with {len(self.zone)} zones and a total area of {self.area} m2."


class GreenRetrofitResult:
    
    VALID_DIGITS = 2
    
    def __init__(self,
        model :GreenRetrofitModel,
        result_demand:idragon.EnergyPlusResult|None,
        result_use   :idragon.EnergyPlusResult     ,
        *,
        meta:dict|None=None,
        ) -> None:

        self.model  = model
        self.result_demand = self._native_result(result_demand)
        self.result_use    = self._native_result(result_use)
        self.meta = {"version": PackageInfo.VERSION, **(meta or {})}

        if result_demand is not None and result_demand.tbl is None:
            raise EnergyPlusError(self.result_demand.err)
        if result_use.tbl is None:
            raise EnergyPlusError(self.result_use.err)        
    
    @staticmethod
    def _native_result(result):
        if result is None or not result.as_dataframe:
            return result
        result = deepcopy(result)
        result.to_native()
        return result

    @staticmethod
    def _sum_monthly(*series):
        return [sum(values) for values in zip(*series)] if series else [0.0]*12

    @staticmethod
    def _round_monthly(values, digits):
        # Preserve the original DataFrame.round vector rounding (scale, round, unscale).
        scale = 10**digits
        return [round(value*scale)/scale for value in values]

    @staticmethod
    def _fraction(numerator, denominator):
        return [min(1.0, max(0.0, n/d)) if d > 0 else 0.0 for n, d in zip(numerator, denominator)]

    def _sum_report(self, report, prefixes):
        if report not in self.result_use.tbl:
            return [0.0]*12
        columns = {col: col for col in self.result_use.tbl[report]["columns"] if col.startswith(tuple(prefixes))}
        return self._sum_monthly(*self.result_use.get_monthly_table(report, columns).values())

    @property
    def area(self) -> float:
        return self.model.area
    
    @property
    def enduse_areas(self) -> dict[str, float]:
        return self.model.enduse_areas
    
    def _has_hotwater_load(self, result:idragon.EnergyPlusResult) -> bool:
        # A completely inactive calendar also omits the fixtures and their meters.
        if any(name.startswith("EPS_DHW_") for name in result.tbl):
            return True
        return any(
            (zone.profile.domestic_hotwater or 0) > 0 and zone.get_area(self.model, include_open=True) > 0
            and zone.profile._get_occupied_mask().max > 0
            for zone in self.model.zone
        )
    
    def get_domestic_hotwater_energy(self) -> list[float]:
        
        """Monthly fixture demand [kWh], or delivered heat for a use-only run."""
        if self.result_demand is None:
            return self.get_hotwater_use()["load"]
        if not self._has_hotwater_load(self.result_demand):
            return [0.0] * 12
        return self.result_demand.get_monthly_table(
            "EPS_DHW_MONTHLY",
            {"load": "EPS_DHW_LOAD [kWh]"},
        )["load"]
        
    def get_hotwater_use(self) -> dict[str, list[float]]:
        """Monthly heat delivered and plant inputs attributable to DHW [kWh]."""
        usage = {name: [0.0]*12 for name in ("load", *Fuel.__members__)}
        if not self.model.hotwater or not self._has_hotwater_load(self.result_use):
            return usage
        heating_loops = {
            supply.source.ID
            for zone in self.model.conditioned_zones
            for supply in zone.supply_systems
            if isinstance(supply.source, HotWaterLoop)
        }
        for index, loop in enumerate(self.model.hotwater, start=1):
            prefix = f"EPS_DHW_{index}"
            columns = {
                "load": f"{prefix}_LOAD [kWh]",
                "heat": f"{prefix}_HEAT [kWh]",
            }
            for system in loop.systems:
                if isinstance(system, DistrictHeating):
                    columns[Fuel.DISTRICTHEATING.name] = f"{prefix}_DISTRICTHEATINGWATER [kWh]"
                    
                elif isinstance(system, (Boiler, AbsorptionChillerHeater)):
                    fuel = Fuel(system.fuel) if isinstance(system, Boiler) else system.boiler_fuel
                    columns[Fuel.ELECTRICITY.name] = f"{prefix}_ELECTRICITY [kWh]"
                    columns[fuel.name] = f"{prefix}_{fuel.to_dragon().value.upper()} [kWh]"
                    
                elif isinstance(system, HydronicHeatPump):
                    columns[Fuel.ELECTRICITY.name] = f"{prefix}_ELECTRICITY [kWh]"
                    
            table = self.result_use.get_monthly_table(f"{prefix}_MONTHLY", columns)
            usage["load"] = self._sum_monthly(usage["load"], table["load"])
            
            # EPlusSimple allocation: a shared loop serves DHW and space heating.
            # Limit the DHW share to the measured input, even with pump heat or carryover.
            share = self._fraction(table["load"], table["heat"]) if loop.ID in heating_loops else [1.0]*12
            for fuel in table.keys() - {"load", "heat"}:
                usage[fuel] = [old + value*fraction for old, value, fraction in zip(usage[fuel], table[fuel], share)]
        return usage
    
    def get_solar_thermal_energy(self) -> dict[str, dict[str, list[float]]]:

        # Monthly heat at the loop [kWh]. It already reduces the load seen by the other sources.
        energy = {}
        for loop in self.model.get_unique_loops().values():
            if not any(isinstance(system, SolarThermalCollector) for system in loop.systems):
                continue

            prefix = f"EPS_SOLAR_{loop.ID}"
            # No plant is generated for a DHW-only loop with an inactive draw schedule.
            if loop in self.model.hotwater and not self._has_hotwater_load(self.result_use):
                if not any(supply.source is loop for zone in self.model.zone for supply in zone.supply_systems):
                    continue

            table = self.result_use.get_monthly_table(f"{prefix}_MONTHLY", {
                "available": f"{prefix}_AVAILABLE [kWh]",
                "used"     : f"{prefix}_USED [kWh]",
            })
            table["unused"] = [max(0.0, a-u) for a,u in zip(table["available"], table["used"])]
            energy[loop.ID] = {key: self._round_monthly(values, 6) for key, values in table.items()}

        return energy
    
    def get_fuel_cell_energy(self) -> dict[str, list[float]]:
        
        if not any(isinstance(system, FuelCellSystem) for system in self.model.generators):
            return {
                key: [0.0] * 12
                for key in ("electricity", "naturalgas", "hotwater")
            }
        
        energy = self.result_use.get_monthly_table(
            "EPS_FUEL_CELL_MONTHLY",
            {
                "electricity": "EPS_FUEL_CELL_ELECTRICITY [kWh]",
                "naturalgas" : "EPS_FUEL_CELL_NATURALGAS [kWh]",
                "hotwater"   : "EPS_FUEL_CELL_HEAT_RECOVERY [kWh]",
            },
        )
        
        # Actual preheat in the plant calculation, not theoretical waste heat.
        if "EPS_DHW_RECOVERY_MONTHLY" in self.result_use.tbl:
            energy["hotwater"] = self.result_use.get_monthly_table(
                "EPS_DHW_RECOVERY_MONTHLY",
                {"hotwater": "EPS_DHW_RECOVERY_APPLIED [kWh]"},
            )["hotwater"]
        else:
            energy["hotwater"] = [0.0] * 12
        return energy

    def get_auxiliary_uses(self) -> dict[str,list[float]]:
        """Fan and pump electricity [kWh], split by the served end use."""
        # KICT/MOLIT (2014), Evaluation Method Standardization, pp.114–119,
        # 156–158, 193–194, 223–225, 233–240.
        uses = {use: [0.0]*12 for use in ("heating", "cooling", "hotwater", "circulation")}
        for report in self.result_use.tbl:
            if report != "EPS_AUXILIARY_MONTHLY" and not re.fullmatch(
                r"EPS_AUX_(DX|SHARED)_\d+_MONTHLY", report,
            ):
                continue
            columns = {
                column.removesuffix(" [kWh]"): column
                for column in self.result_use.tbl[report]["columns"]
                if column.startswith("EPS_AUX_") and column.endswith(" [kWh]")
            }
            table = self.result_use.get_monthly_table(report, columns)
            if report == "EPS_AUXILIARY_MONTHLY":
                for use in uses:
                    name = f"EPS_AUX_{use.upper()}"
                    if name in table:
                        uses[use] = self._sum_monthly(uses[use], table[name])
                continue

            # Allocate standby after the system-timestep active split.
            # Monthly shares when active; annual shares for entirely idle months.
            name = report.removesuffix("_MONTHLY")
            other = "hotwater" if "_SHARED_" in name else "cooling"
            heating = table[f"{name}_HEATING"]
            remaining = table[f"{name}_{other.upper()}"]
            idle = table[f"{name}_IDLE"]
            active = self._sum_monthly(heating, remaining)
            annual = sum(active)
            default = sum(heating)/annual if annual > 0 else float(any(zone.is_heatable for zone in self.model.zone))
            ratio = [h/a if a > 0 else default for h,a in zip(heating,active)]
            uses["heating"] = [old+h+i*r for old,h,i,r in zip(uses["heating"],heating,idle,ratio)]
            uses[other] = [old+o+i*(1-r) for old,o,i,r in zip(uses[other],remaining,idle,ratio)]

        return uses    

    def get_crankcase_heating_use(self) -> list[float]:
        """VRF crankcase electricity [kWh] to move from native Cooling to Heating."""
        heating = [0.0]*12
        for report in self.result_use.tbl:
            if not re.fullmatch(r"EPS_CRANKCASE_\d+_MONTHLY", report):
                continue
            prefix = report.removesuffix("_MONTHLY")
            uses = ("HEATING", "IDLE", "LOAD_HEATING", "LOAD_COOLING")
            columns = {use: f"{prefix}_{use} [kWh]" for use in uses}
            table = self.result_use.get_monthly_table(report, columns)

            # There is no actual mode while idle. Allocate by this unit's
            # monthly delivered heat/cool ratio; annual ratio if month is idle.
            # If never active all year, keep the existing native Cooling label.
            load = self._sum_monthly(table["LOAD_HEATING"], table["LOAD_COOLING"])
            annual = sum(load)
            default = sum(table["LOAD_HEATING"])/annual if annual > 0 else 0.0
            ratio = [h/l if l > 0 else default for h,l in zip(table["LOAD_HEATING"],load)]
            heating = [old+h+i*r for old,h,i,r in zip(heating,table["HEATING"],table["IDLE"],ratio)]

        return heating

    def to_demands(self) -> dict[str,list[float]]|None:
        """Monthly demand in kWh/m2; None when demand was not calculated."""
        if self.result_demand is None:
            return None
        demand = self.result_demand.get_demand_monthly(expected_system_count=len(self.model.conditioned_zones))
        demand["hotwater"] = self.get_domestic_hotwater_energy()
        demand["lighting"] = self._sum_report("EndUseEnergyConsumptionElectricityMonthly", ("INTERIORLIGHTS","EXTERIORLIGHTS"))
        areas = self.enduse_areas
        for use, values in demand.items():
            area = areas[use]
            if area == 0 and any(values):
                raise ValueError(f"Nonzero {use} demand with zero area.")
            demand[use] = [v/(area or 1) for v in values]
        return demand

    def to_site_uses(self) -> dict[str,dict[str,list[float]]]:
        
        usecol_map = {
            "heating"    : ["HEATING"],
            "cooling"    : ["COOLING","HEATREJECTION"],
            "lighting"   : ["INTERIORLIGHTS","EXTERIORLIGHTS"],
            "equipment"  : ["INTERIOREQUIPMENT"],
            "circulation": ["FANS","PUMPS","HEATRECOVERY"],
            "hotwater"   : ["WATERSYSTEMS"],
            "generators" : []
        }
        
        fuel_name_in_energyplus = {
            Fuel.ELECTRICITY    : "Electricity",
            Fuel.NATURALGAS     : "NaturalGas" ,
            Fuel.LPG            : "Propane"    ,
            Fuel.OIL            : "Diesel"     ,
            Fuel.BIOMASS        : "Coal"       ,
        }
        
        site = {use: {fuel.name: [0.0]*12 for fuel in Fuel} for use in usecol_map}
        for fuel_type, ep_name in fuel_name_in_energyplus.items():
            report = f"EndUseEnergyConsumption{ep_name}Monthly"
            for use, prefixes in usecol_map.items():
                site[use][fuel_type.name] = self._sum_report(report, prefixes)

        # Reclassify electricity using actual fan/pump end uses before normalization.
        aux = self.get_auxiliary_uses()
        fuel = Fuel.ELECTRICITY.name
        if any(abs(n-a) > 0.03 for n,a in zip(site["circulation"][fuel], self._sum_monthly(*aux.values()))):
            raise ValueError("Fan/pump electricity balance mismatch; rerun with auxiliary output meters.")
        for use in ("heating", "cooling", "hotwater"):
            site[use][fuel] = self._sum_monthly(site[use][fuel], aux[use])
        site["circulation"][fuel] = aux["circulation"]

        crankcase = self.get_crankcase_heating_use()
        if not any(zone.is_coolable for zone in self.model.zone):
            crankcase = [r if abs(c-r)>0.0051 else c for c,r in zip(site["cooling"][fuel],crankcase)]
        site["heating"][fuel] = self._sum_monthly(site["heating"][fuel], crankcase)
        site["cooling"][fuel] = [c-r for c,r in zip(site["cooling"][fuel],crankcase)]

        report = "EPS_DISTRICT_MONTHLY"
        if report in self.result_use.tbl:
            columns = self.result_use.tbl[report]["columns"]
            column = "DISTRICTHEATINGWATER:PLANT [kWh]"
            if column in columns:
                total = self.result_use.get_monthly_table(report, {"total":column})["total"]
                cooling = self._sum_report("EPS_ABSORPTION_DISTRICT_MONTHLY", ("EPS_DISTRICT_ABSORPTION_COOLING [kWh]",))
                site["heating"][Fuel.DISTRICTHEATING.name] = [t-c for t,c in zip(total,cooling)]
                site["cooling"][Fuel.DISTRICTHEATING.name] = cooling
            column = "DISTRICTCOOLING:PLANT [kWh]"
            if column in columns:
                site["cooling"][Fuel.DISTRICTCOOLING.name] = self.result_use.get_monthly_table(report, {"cooling":column})["cooling"]

        # Reclassify DHW source energy before rounding.
        hotwater = self.get_hotwater_use()
        fuel_cell_energy = self.get_fuel_cell_energy()
        for fuel in site["heating"]:
            heating = site["heating"][fuel]
            water = site["hotwater"][fuel]
            dhw = hotwater[fuel]
            if not any(zone.is_heatable for zone in self.model.zone) and self.model.hotwater:
                dhw = [d if abs(h-d)>0.0051 else h for h,d in zip(heating,dhw)]
            site["heating"][fuel] = [max(0.0,h-d) for h,d in zip(heating,dhw)]
            site["hotwater"][fuel] = self._sum_monthly(water, dhw)

        if any(isinstance(system, FuelCellSystem) for system in self.model.generators):
            site["generators"][Fuel.NATURALGAS.name] = [-value for value in fuel_cell_energy["naturalgas"]]

        report = "ELECTRICITYBALANCEMONTHLY"
        if report in self.result_use.tbl:
            columns = {column.split(" [")[0]: column for column in self.result_use.tbl[report]["columns"]}
            balance = self.result_use.get_monthly_table(report, {
                "produced": columns["ELECTRICITYPRODUCED:FACILITY"],
                "surplus": columns["ELECTRICITYSURPLUSSOLD:FACILITY"],
            })
            site["generators"][Fuel.ELECTRICITY.name] = [max(0.0,p-s) for p,s in zip(balance["produced"], balance["surplus"])]

        areas = self.enduse_areas
        for use, fuels in site.items():
            area = areas["generation" if use == "generators" else use]
            if area == 0 and any(abs(v)>1e-9 for values in fuels.values() for v in values):
                raise ValueError(f"Nonzero {use} energy with zero area.")
            for fuel, values in fuels.items():
                fuels[fuel] = [round(v/(area or 1),self.VALID_DIGITS) for v in values]
        return site

    def _convert_uses(self, coefficients, site=None) -> dict:
        if site is None:
            site = self.to_site_uses()
        return {use: {fuel: [round(v*coefficients[fuel].value, self.VALID_DIGITS) for v in values]
                      for fuel,values in fuels.items()} for use,fuels in site.items()}

    def to_source_uses(self) -> dict:
        return self._convert_uses(Site2Source)

    def to_co2(self) -> dict:
        return self._convert_uses(Site2CO2)

    def to_cost(self) -> dict:
        return self._convert_uses(Site2Cost)

    def get_averaged_unmet(self, mode:Literal["heating", "cooling"]) -> tuple[float|None,float|None]:
        if mode == "heating":
            zones = [zone for zone in self.model.zone if zone.is_heatable]
        elif mode == "cooling":
            zones = [zone for zone in self.model.zone if zone.is_coolable]
        else:
            raise ValueError(f"Unknown HVAC mode: {mode}")
        areas = {zone.ID.upper(): zone.get_area(self.model, include_open=True) for zone in zones
                 if zone.get_area(self.model, include_open=True)>0}
        table = self.result_use.tbl.get("EPS_UNMET_ANNUAL")
        if not areas or table is None:
            return None, None
        rows = dict(zip(table["index"],table["data"]))
        fields = {name:i for i,name in enumerate(table["columns"])}
        weight_sum = delta_sum = 0.0
        for zone, area in areas.items():
            row = rows[zone]
            hours = float(row[fields[f"{mode}_hours"]])
            if not math.isfinite(hours) or hours < 0:
                raise ValueError(f"Invalid {mode} unmet hours.")
            weight = hours*area
            weight_sum += weight
            if weight > 0:
                temperature = float(row[fields[f"{mode}_temperature"]])
                setpoint = float(row[fields[f"{mode}_setpoint"]])
                delta = setpoint-temperature if mode=="heating" else temperature-setpoint
                if not math.isfinite(delta):
                    raise ValueError(f"Invalid {mode} unmet temperature deviation.")
                delta_sum += delta*weight
        return (weight_sum/sum(areas.values()), delta_sum/weight_sum) if weight_sum else (0.0,None)

    def to_alternative_energy(self) -> dict:

        electricity = {name:[0.0]*12 for name in ("pv","wind","fuel_cell")}
        for name in ("pv","wind"):
            report = f"EPS_{name.upper()}_MONTHLY"
            if report in self.result_use.tbl:
                electricity[name] = self.result_use.get_monthly_table(report, {name:f"EPS_{name.upper()}_ELECTRICITY [kWh]"})[name]

        hotwater = {name:[0.0]*12 for name in ("solar_thermal","fuel_cell")}
        if any(isinstance(system,FuelCellSystem) for system in self.model.generators):
            fc = self.result_use.get_monthly_table("EPS_FUEL_CELL_MONTHLY", {
                "electricity":"EPS_FUEL_CELL_ELECTRICITY [kWh]", "hotwater":"EPS_FUEL_CELL_HEAT_RECOVERY [kWh]",
            })
            electricity["fuel_cell"] = fc["electricity"]
            hotwater["fuel_cell"] = fc["hotwater"]

        onsite = [0.0]*12
        purchased = [0.0]*12
        report = "ELECTRICITYBALANCEMONTHLY"
        if report in self.result_use.tbl:
            columns = {column.split(" [")[0]:column for column in self.result_use.tbl[report]["columns"]}
            balance = self.result_use.get_monthly_table(report, {
                "production":columns["ELECTRICITYPRODUCED:FACILITY"],
                "purchased":columns["ELECTRICITYPURCHASED:FACILITY"],
                "surplus":columns["ELECTRICITYSURPLUSSOLD:FACILITY"],
            })
            onsite = [max(0.0,p-s) for p,s in zip(balance["production"],balance["surplus"])]
            purchased = balance["purchased"]

        electricity_used = {name:[0.0]*12 for name in electricity}
        if "EPS_GENERATION_USE_MONTHLY" in self.result_use.tbl:
            electricity_used = self.result_use.get_monthly_table("EPS_GENERATION_USE_MONTHLY", {
                name:f"EPS_GENERATION_USED_{name.upper()} [kWh]" for name in electricity
            })
            if any(abs(used-total)>0.03 for used,total in zip(self._sum_monthly(*electricity_used.values()),onsite)):
                raise ValueError("Generation utilization and facility electricity balance mismatch.")
        elif any(sum(values)>0 for values in electricity.values()):
            raise ValueError("Missing generation utilization reports; rerun the IDF.")
        electricity_total = self._sum_monthly(purchased, onsite)

        hotwater_used = hotwater.copy()
        if "EPS_DHW_RECOVERY_MONTHLY" in self.result_use.tbl:
            hotwater_used["fuel_cell"] = [max(0.0,v) for v in self.result_use.get_monthly_table(
                "EPS_DHW_RECOVERY_MONTHLY", {"applied":"EPS_DHW_RECOVERY_APPLIED [kWh]"})["applied"]]
        else:
            hotwater_used["fuel_cell"] = [0.0]*12
        solar = self.get_solar_thermal_energy()
        for index, loop in enumerate(self.model.hotwater,start=1):
            report = f"EPS_DHW_{index}_MONTHLY"
            if loop.ID not in solar or report not in self.result_use.tbl:
                continue
            load = self.result_use.get_monthly_table(report, {"load":f"EPS_DHW_{index}_LOAD [kWh]", "heat":f"EPS_DHW_{index}_HEAT [kWh]"})
            shared = any(supply.source is loop for zone in self.model.conditioned_zones for supply in zone.supply_systems)
            fraction = self._fraction(load["load"],load["heat"]) if shared else [1.0]*12
            hotwater["solar_thermal"] = [o+a*f for o,a,f in zip(hotwater["solar_thermal"],solar[loop.ID]["available"],fraction)]
            hotwater_used["solar_thermal"] = [o+min(u*f,max(0.0,l)) for o,u,f,l in zip(hotwater_used["solar_thermal"],solar[loop.ID]["used"],fraction,load["load"])]
        hotwater_total = self._sum_monthly(self.get_hotwater_use()["load"],hotwater_used["fuel_cell"])

        lighting_used = {name:[0.0]*12 for name in ("prism","light_duct")}
        for zone in self.model.zone:
            prefix = "EPS_DL_" + zone.ID.encode().hex().upper()
            report = f"{prefix}_MONTHLY"
            if report not in self.result_use.tbl or zone.effective_daylight_area <= 0:
                continue
            saved = self.result_use.get_monthly_table(report,{"saved":f"{prefix}_SAVED [kWh]"})["saved"]
            for name, kind in (("prism",Prism),("light_duct",LightDuct)):
                area = sum(system.area*system.efficiency for system in zone.lighting_systems if isinstance(system,kind))
                lighting_used[name] = [o+v*area/zone.effective_daylight_area for o,v in zip(lighting_used[name],saved)]
        lighting = self._sum_report("EndUseEnergyConsumptionElectricityMonthly",("INTERIORLIGHTS","EXTERIORLIGHTS"))
        lighting_total = self._sum_monthly(lighting,*lighting_used.values())

        results = {}
        for name,production,utilization,total_use in (
            ("electricity",electricity,electricity_used,electricity_total),
            ("hotwater",hotwater,hotwater_used,hotwater_total),
            ("lighting",None,lighting_used,lighting_total),
        ):
            result = {}
            utilization["total"] = self._sum_monthly(*utilization.values())
            if production is not None:
                production["total"] = self._sum_monthly(*production.values())
            for kind, used in utilization.items():
                result[f"{kind}_production"] = None if production is None else self._round_monthly(production[kind], self.VALID_DIGITS)
                result[f"{kind}_utilization"] = self._round_monthly(used, self.VALID_DIGITS)
                result[f"{kind}_utilization_ratio"] = None if production is None else [round(u/p,4) if p>0 else None for u,p in zip(used,production[kind])]
            result["total_use"] = self._round_monthly(total_use, self.VALID_DIGITS)
            result["share"] = [round(u/t,4) if t>0 else None for u,t in zip(utilization["total"],total_use)]
            results[name] = result
        return results

    def to_dict(self) -> dict:
        
        def rounded(value, digit=self.VALID_DIGITS):
            return round(value, digit) if value is not None else None
        
        df_demands = self.to_demands()
        df_site = self.to_site_uses()
        df_source = self._convert_uses(Site2Source,df_site)
        df_co2 = self._convert_uses(Site2CO2,df_site)
        df_cost = self._convert_uses(Site2Cost,df_site)
        unmet_heating_hours, unmet_heating_deltaT = self.get_averaged_unmet("heating")
        unmet_cooling_hours, unmet_cooling_deltaT = self.get_averaged_unmet("cooling")
        
        # convert result dataframe to a dictionary tree
        result_dict = {
            "meta": self.meta,
            "building": {
                "area": self.model.enduse_areas,
                "specs": {
                    "averaged_exteriorwall_u" : rounded(self.model.averaged_exteriorwall_Uvalue,3),
                    "averaged_exteriorroof_u" : rounded(self.model.averaged_exteriorroof_Uvalue,3),
                    "averaged_exteriorfloor_u": rounded(self.model.averaged_exteriorfloor_Uvalue,3),
                    "averaged_window_u"       : rounded(self.model.averaged_window_Uvalue,3),
                    "averaged_light_density"  : rounded(self.model.averaged_lightdensity,2),
                },
                "profiles": {
                    "averaged_operational_hours": rounded(self.model.averaged_operational_hours,1),
                    "averaged_conditioned_zone_heating_setpoint": rounded(self.model.averaged_conditioned_zone_heating_setpoint,2),
                    "averaged_conditioned_zone_cooling_setpoint": rounded(self.model.averaged_conditioned_zone_cooling_setpoint,2),
                },
            },
            "energy_results": {
                "demands"    : {key:self._round_monthly(values,self.VALID_DIGITS) for key,values in df_demands.items()} if df_demands is not None else None,
                "site_uses"  : df_site,
                "source_uses": df_source,
                "co2"        : df_co2,
                "cost"       : df_cost,
            },
            "hvac_results": {
                "comfort": {
                    "averaged_heating_unmet_hours": rounded(unmet_heating_hours),
                    "averaged_cooling_unmet_hours": rounded(unmet_cooling_hours),
                    "averaged_heating_unmet_deltaT": rounded(unmet_heating_deltaT),
                    "averaged_cooling_unmet_deltaT": rounded(unmet_cooling_deltaT),   
                },
                "alternative_energy": self.to_alternative_energy(),
            },
        }
        
        return result_dict

    
    def write(self,
        filepath:str
        ) -> None:
        
        # convert the result to a dictionary tree
        result_dict = self.to_dict()

        # write the dictionary tree in JSON format
        with open(filepath, "w", encoding="UTF-8") as f:
            # format the dictionary into a json string
            json_str = json.dumps(result_dict, ensure_ascii=False, indent=4)
            # collapse each multiline list onto one line
            json_str = re.sub(r"\[\s+([^\[\]]+?)\s+\]", lambda m: f"[{' '.join(m.group(1).split())}]", json_str)
            # write
            f.write(json_str)

        return
