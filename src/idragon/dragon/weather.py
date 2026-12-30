# ------------------------------------------------------------------------ #
#                                  MODULES                                 #
# ------------------------------------------------------------------------ #

# built-in modules
from __future__ import annotations
import csv
import math
import warnings
from pathlib import Path
from calendar import monthrange
from typing import TYPE_CHECKING

# third-party modules

# local modules
from ..imugi import IdfObject
from ..common import Setting
from .construction import Construction
from .profile import (
    Schedule,
    ScheduleType,
)

if TYPE_CHECKING:
    from .shape import Zone


# ---------------------------------------------------------------------------- #
#                                    CLASSES                                   #
# ---------------------------------------------------------------------------- #

class EnergyPlusWeather:

    # EnergyPlus 26.2, Auxiliary Programs: EPW data dictionary.
    # https://energyplus.readthedocs.io/en/v26.2.0/auxiliary-programs/auxiliary-programs.html
    # Keep the EPW units, original source years and end-of-hour clock.
    COLUMNS = (
        "year", "month", "day", "hour", "minute", "data_source_flags",
        "dry_bulb_temperature", "dew_point_temperature",
        "relative_humidity", "atmospheric_pressure",
        "extraterrestrial_horizontal_radiation", "extraterrestrial_direct_normal_radiation",
        "horizontal_infrared_radiation", "global_horizontal_radiation",
        "direct_normal_radiation", "diffuse_horizontal_radiation",
        "global_horizontal_illuminance", "direct_normal_illuminance",
        "diffuse_horizontal_illuminance", "zenith_luminance",
        "wind_direction", "wind_speed", "total_sky_cover", "opaque_sky_cover",
        "visibility", "ceiling_height", "present_weather_observation",
        "present_weather_codes", "precipitable_water", "aerosol_optical_depth",
        "snow_depth", "days_since_last_snow", "albedo",
        "liquid_precipitation_depth", "liquid_precipitation_quantity",
    )

    # ISO 13370:2017, Table 7, category 2 when soil type is unknown.
    # https://www.iso.org/standard/65716.html
    SOIL_CONDUCTIVITY = 2.0
    SOIL_DENSITY = 2000.0
    SOIL_SPECIFIC_HEAT = 1000.0
    SOIL_DEPTH = 0.5  # ISO 13370:2017 Annex F [m]

    def __init__(self, epw_path:str|Path) -> None:

        self.path = Path(epw_path)
        with open(self.path, encoding="utf-8-sig", newline="") as file:
            reader = csv.reader(file)
            header = [next(reader, []) for _ in range(8)]
            rows = [row for row in reader if row]

        if (
            any(not row for row in header)
            or header[0][0] != "LOCATION"
            or header[3][0] != "GROUND TEMPERATURES"
            or header[7][0] != "DATA PERIODS"
            or len(header[0]) != 10
        ):
            raise ValueError("Invalid EPW header.")
        if any(len(row) != len(self.COLUMNS) for row in rows):
            raise ValueError("Invalid EPW hourly data record.")

        self.header = {row[0]: tuple(row[1:]) for row in header}
        location = header[0]
        self.location = {
            "city": location[1],
            "state": location[2],
            "country": location[3],
            "source": location[4],
            "wmo": location[5],
            "latitude": float(location[6]),
            "longitude": float(location[7]),
            "time_zone": float(location[8]),
            "elevation": float(location[9]),
        }

        self._rows = rows
        self._data = None
        temperatures = [[] for _ in range(12)]
        for row in rows:
            try:
                month = float(row[1])
                temperature = float(row[6])
            except ValueError:
                raise ValueError("Invalid or missing EPW month or outdoor dry-bulb temperature.")
            if month not in range(1, 13) or not -70 <= temperature <= 70:
                raise ValueError("Invalid or missing EPW month or outdoor dry-bulb temperature.")
            temperatures[int(month)-1].append(temperature)
        self.monthly_hours = tuple(len(values) for values in temperatures)
        for m, hours in enumerate(self.monthly_hours, start=1):
            expected = monthrange(2025, m)[1] * 24
            allowed = (expected, expected + 24) if m == 2 else (expected,)
            if hours not in allowed:
                raise ValueError(f"EPW requires a complete hourly year; month {m} has {hours} records.")

        self.monthly_outdoor_temperatures = tuple(sum(values) / len(values) for values in temperatures)

        # Retain all depths' monthly temperatures, not just the deepest mean.
        fields = header[3]
        count = int(fields[1])
        if count < 0 or len(fields) != 2 + 16 * count:
            raise ValueError("Invalid EPW ground temperature record.")
        self.ground_temperatures = {}
        for index in range(count):
            start = 2 + 16 * index
            depth = float(fields[start])
            values = tuple(float(v) for v in fields[start+4:start+16])
            if not math.isfinite(depth) or depth <= 0 or any(not math.isfinite(v) or not -70 <= v <= 70 for v in values):
                raise ValueError("Invalid or missing EPW ground temperatures.")
            self.ground_temperatures[depth] = values

    @property
    def data(self):
        # Full hourly DataFrame is optional; the simulation uses native monthly data.
        if self._data is None:
            import pandas as pd
            self._data = pd.DataFrame(self._rows, columns=self.COLUMNS)
            for column in self.COLUMNS:
                if column not in ("data_source_flags", "present_weather_codes"):
                    self._data[column] = pd.to_numeric(self._data[column], errors="coerce")
        return self._data

    @property
    def annual_ground_temperature(self) -> float:

        # Use the deepest available annual mean, not seasonal shallow soil
        # temperature as a borehole fluid-temperature prediction.
        values = (
            self.ground_temperatures[max(self.ground_temperatures)]
            if self.ground_temperatures else self.monthly_outdoor_temperatures
        )
        return sum(v*n for v,n in zip(values,self.monthly_hours)) / sum(self.monthly_hours)

    def get_monthly_river_temperatures(self) -> tuple[float, ...]:

        # Punzet et al. (2012), Journal of Hydrometeorology.
        # https://doi.org/10.1175/JHM-D-11-0138.1
        # Application with rounded global coefficients: https://pmc.ncbi.nlm.nih.gov/articles/PMC11665863/
        return tuple(32 / (1 + math.exp(1.94 - 0.13*t)) for t in self.monthly_outdoor_temperatures)

    def get_water_source_temperatures(self) -> tuple[tuple[float, ...], tuple[float, ...]]:

        # Idealized closed-loop water exchanger: representative 2 K approach.
        # ASHRAE Handbook 2023 HVAC Applications, Ch. 35.
        # https://handbook.ashrae.org/Handbooks/A23/SI/A23_Ch35/a23_ch35_si.aspx
        river = self.get_monthly_river_temperatures()
        return tuple(t-2 for t in river), tuple(t+2 for t in river)

    def get_ground_source_temperatures(self) -> tuple[float, float]:

        # Vertical closed-loop geothermal: representative operation offsets.
        # Nam (2014), regional GSHP simulation, Table 2.
        # https://www.kieae.kr/_PR/view/index.php?aidx=2572&bidx=214
        temperature = self.annual_ground_temperature
        return temperature-5, temperature+6

    @staticmethod
    def get_iso_ground_geometry(zones:list[Zone]) -> tuple[float, float, float]|None:

        # ISO 13370: slab area and exposed perimeter of the zone geometry.
        # Use existing dragon surfaces; GRM removes exterior @open walls (Q4).
        # Missing opening lengths cannot be reconstructed. P is the available
        # exterior-wall length, not an exact perimeter for such open models.
        # Only flat, ground-contact slabs without ground walls are supported.
        ground_zones = [
            zone for zone in zones
            if any(srf.type == "floor" and srf.boundary == "ground" for srf in zone.surface)
        ]
        if not ground_zones:
            return None
        if any(srf.type == "wall" and srf.boundary == "ground" for zone in zones for srf in zone.surface):
            return None
        floors = [
            srf for zone in ground_zones for srf in zone.surface
            if srf.type == "floor" and srf.boundary == "ground"
        ]
        elevations = [v.z for srf in floors for v in srf.vertex]
        if not math.isclose(min(elevations), max(elevations), abs_tol=1e-6):
            return None

        area = sum(srf.area for srf in floors)
        exterior_walls = [
            srf for zone in ground_zones for srf in zone.surface
            if srf.type == "wall" and srf.boundary == "outdoors"
        ]
        if any(srf.height <= 0 for srf in exterior_walls):
            return None
        widths = [srf.area / srf.height for srf in exterior_walls]
        perimeter = sum(widths)
        if area <= 0 or perimeter <= 0:
            return None

        # Use actual resolved layers; keep the representative 0.3 m
        # assumption only if the wall has no usable layer construction.
        wall_thickness = sum(
            width * (srf.construction.thickness
                if isinstance(srf.construction, Construction) and srf.construction.layers else 0.3)
            for srf,width in zip(exterior_walls,widths)
        ) / perimeter
        return area, perimeter, wall_thickness

    def get_iso_ground_indoor_temperatures(self, zones:list[Zone]) -> tuple[float,...]:

        # The virtual ground boundary needs monthly room-temperature estimates.
        # EPlusSimple assumption: clip the outdoor monthly mean by the available
        # zone heating/cooling setpoints during available hours; use the
        # outdoor proxy for an unconditioned month or zone. Assume the
        # occupied-period estimate represents the monthly indoor environment
        # (not instantaneous cooling to outdoors overnight). Area-weight it.
        monthly_outdoor_temperatures = self.monthly_outdoor_temperatures
        totals = [0.0] * 12
        total_area = 0.0
        cached = {}
        for zone in zones:
            area = sum(srf.area for srf in zone.surface if srf.type == "floor" and srf.boundary == "ground")
            if area <= 0:
                continue
            total_area += area
            profile = zone.profile
            heating = zone.is_conditioned and zone.supply.heatable and profile.heating_setpoint is not None
            cooling = zone.is_conditioned and zone.supply.coolable and profile.cooling_setpoint is not None
            key = (profile.name,heating,cooling)
            if key not in cached:
                if not (heating or cooling):
                    cached[key] = monthly_outdoor_temperatures
                else:
                    availability = profile.hvac_availability.dayschedules
                    heating_days = profile.heating_setpoint.dayschedules if heating else None
                    cooling_days = profile.cooling_setpoint.dayschedules if cooling else None
                    monthly_totals = [0.0] * 12
                    counts = [0] * 12
                    for d,date in enumerate(Schedule.TIME_TUPLE):
                        month = date.month - 1
                        for step,active in enumerate(availability[d].data):
                            temp = monthly_outdoor_temperatures[month]
                            if not active:
                                continue
                            if heating:
                                temp = max(temp,heating_days[d].data[step])
                            if cooling:
                                temp = min(temp,cooling_days[d].data[step])
                            monthly_totals[month] += temp
                            counts[month] += 1
                    cached[key] = tuple(v/n if n else monthly_outdoor_temperatures[m] for m,(v,n) in enumerate(zip(monthly_totals,counts)))
            for month,temp in enumerate(cached[key]):
                totals[month] += temp * area

        return tuple(v/total_area for v in totals) if total_area else monthly_outdoor_temperatures

    def get_iso_ground_boundary(self,
        ground_geometry:tuple[float, float, float],
        resistance:float,
        monthly_indoor_temperatures:tuple[float, ...],
        ) -> tuple[float, tuple[float, ...]]:

        """Return virtual soil resistance [m2 K/W] and monthly boundary temperatures [C]."""
        indoor = monthly_indoor_temperatures
        outdoor = self.monthly_outdoor_temperatures
        if any(len(t) != 12 or not all(math.isfinite(v) for v in t) for t in (indoor,outdoor)):
            raise ValueError("Expected 12 finite monthly indoor and outdoor temperatures.")

        area, perimeter, wall_thickness = ground_geometry
        if min(area, perimeter, wall_thickness) <= 0:
            raise ValueError("Invalid slab-on-ground geometry.")

        conductivity = self.SOIL_CONDUCTIVITY
        density = self.SOIL_DENSITY
        specific_heat = self.SOIL_SPECIFIC_HEAT
        soil_depth = self.SOIL_DEPTH
        rsi, rse = 0.17, 0.04  # ISO 6946 horizontal floor, downward flow
        characteristic_dimension = 2 * area / perimeter
        penetration_depth = math.sqrt(31536000 * conductivity / (math.pi * density * specific_heat))
        days = [monthrange(Setting.DEFAULT_YEAR, m)[1] for m in range(1,13)]
        indoor_mean = sum(t*n for t,n in zip(indoor,days)) / sum(days)
        outdoor_mean = sum(t*n for t,n in zip(outdoor,days)) / sum(days)

        # ISO 13370:2007 9.1 / ISO 13370:2017 7.1: area-related steady transmittance.
        equivalent_thickness = wall_thickness + conductivity * (rsi + resistance + rse)
        if equivalent_thickness < characteristic_dimension:
            u = (
                2 * conductivity / (math.pi * characteristic_dimension + equivalent_thickness)
                * math.log1p(math.pi * characteristic_dimension / equivalent_thickness)
            )
        else:
            u = conductivity / (0.457 * characteristic_dimension + equivalent_thickness)

        # ISO 13370:2017 H.4.1 / H.4.2 (also 2007 Annex F.4).
        # UK official Home Energy Model reference implementation:
        # https://github.com/communitiesuk/epb-home-energy-model/blob/c4cbba83e497834c353b84529e4a81c3be8482fa/src/core/space_heat_demand/building_element.rs#L958-L975
        hpi = conductivity / equivalent_thickness * math.sqrt(2 / ((1 + penetration_depth/equivalent_thickness)**2 + 1))
        hpe = 0.37 * perimeter/area * conductivity * math.log1p(penetration_depth/equivalent_thickness)
        # ISO 13370:2017 C.4, explicitly used by Annex F.2: monthly averages (alpha=beta=0).
        # https://previewnorm.com/iso/ISO%2013370-2017%20PDF.pdf#page=38
        # No separate edge thermal bridge is defined in GRM. Actual transient response
        # is calculated by EnergyPlus in the original floor and 0.5 m soil layer.
        heat_fluxes = [
            u * (indoor_mean - outdoor_mean) + hpi * (ti - indoor_mean) + hpe * (outdoor_mean - te)
            for ti,te in zip(indoor,outdoor)
        ]

        # ISO 13370:2017 Annex F (F.1, F.2): virtual resistance and prescribed monthly boundary.
        # https://previewnorm.com/iso/ISO%2013370-2017%20PDF.pdf#page=48
        virtual_resistance = 1/u - rsi - resistance - soil_depth/conductivity
        virtual_temperatures = [t - q/u for t,q in zip(indoor,heat_fluxes)]
        return virtual_resistance, tuple(virtual_temperatures)

    def to_idf_ground_boundary_object(self,
        surface_name:str,
        ground_geometry:tuple[float, float, float],
        resistance:float,
        monthly_indoor_temperatures:tuple[float, ...],
        ) -> list[IdfObject]:

        # ISO 13370:2017 Annex F.1/F.2. Return new objects only.
        virtual_resistance, virtual_temperatures = self.get_iso_ground_boundary(
            ground_geometry, resistance, monthly_indoor_temperatures,
        )
        if virtual_resistance <= 0:
            warnings.warn(f"ISO 13370 skipped {surface_name}: nonpositive virtual soil resistance.")
            return []

        soil_name = "EPS_ISO13370_SOIL"
        virtual_name = f"EPS_ISO13370_R:{surface_name}"
        schedule_name = f"EPS_ISO13370_T:{surface_name}"
        boundary_name = f"EPS_ISO13370_BC:{surface_name}"

        fields = [schedule_name, ScheduleType.TEMPERATURE.idf_objname]
        for month, temperature in enumerate(virtual_temperatures,1):
            day = monthrange(Setting.DEFAULT_YEAR, month)[1]
            fields.extend([f"Through: {month}/{day}", "For: AllDays", "Until: 24:00", temperature])

        return [
            IdfObject("Material", [
                soil_name, "MediumRough", self.SOIL_DEPTH, self.SOIL_CONDUCTIVITY,
                self.SOIL_DENSITY, self.SOIL_SPECIFIC_HEAT, 0.9, 0.7, 0.7,
            ]),
            IdfObject("Material:NoMass", [virtual_name, "MediumRough", virtual_resistance, 0.9, 0.7, 0.7]),
            IdfObject("Schedule:Compact", fields),
            IdfObject("SurfaceProperty:OtherSideCoefficients", [boundary_name, 0, 1, 1, 0, 0, 0, 0, schedule_name]),
        ]
