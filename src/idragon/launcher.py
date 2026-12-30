
# ------------------------------------------------------------------------ #
#                                  MODULES                                 #
# ------------------------------------------------------------------------ #

# built-in modules
from __future__ import annotations
import os
import re
import sys
import csv
import math
import shutil
import tempfile
import subprocess
from io       import StringIO
from copy     import deepcopy
from time     import perf_counter
from datetime import datetime
from pathlib  import Path
from concurrent.futures import ThreadPoolExecutor
from threading  import Lock
from contextlib import nullcontext

# third-party modules
from tqdm import tqdm

# local modules
from .constants import (
    Directory  ,
    PackageInfo,
)
from .common import (
    Version    ,
    Setting    ,
)

# ---------------------------------------------------------------------------- #
#                                  EXCEPTIONS                                  #
# ---------------------------------------------------------------------------- #

class ExecutableEnergyPlusNotFoundError(Exception):
    pass

# ---------------------------------------------------------------------------- #
#                          MANAGE ENERGYPLUS RESULTS                           #
# ---------------------------------------------------------------------------- #

class EnergyPlusResult:
    
    SUPPORTED_EXTENSIONS = (".err", ".audit", ".bnd", ".eio", "tbl.csv", "tbl.html", "tbl.xml")
    
    def __init__(self,
        *args,
        as_dataframe:bool=True,
        ) -> None:
        
        self.as_dataframe = False
        # default results
        self.audit = None
        self.err   = None
        self.bnd   = None
        self.tbl   = None
        self.sizing = None
        
        if len(args) == 0:
            pass
        
        # parse results
        for file in args:
            if not os.path.exists(file):
                raise FileNotFoundError(
                    f"'{file}' is not an existing EnergyPlus output file."
                )
            
            with open(file, encoding="UTF-8", errors="ignore") as f:
                text = f.read()
            
            if file.endswith(".err"):
                elapsed_time, warnings = EnergyPlusResult.parse_err(text, as_dataframe=False)
                self.time = elapsed_time
                self.err  = warnings
             
            elif file.endswith(".audit"):
                self.audit = EnergyPlusResult.parse_audit(text)
                
            elif file.endswith(".eio"):
                self.sizing = EnergyPlusResult.parse_sizing(text)

            elif file.endswith(".bnd"):
                self.bnd = EnergyPlusResult.parse_bnd(text, as_dataframe=False)
        
            elif match:=re.match(r".+tbl\.(?P<extension>csv|html|xml)$", file):
                self.tbl = EnergyPlusResult.parse_table(text, match.group("extension"), as_dataframe=False)
        
        if as_dataframe:
            self.to_dataframe()

    def to_dataframe(self) -> None:
        """Convert the public tabular views only, after parsing and merging."""
        if self.as_dataframe:
            return
        import pandas as pd
        if self.err is not None:
            self.err = pd.DataFrame(self.err, columns=["type", "title"])
        if self.bnd is not None:
            self.bnd = {name: pd.DataFrame(**table) for name, table in self.bnd.items()}
        if self.tbl is not None:
            self.tbl = {name: pd.DataFrame(**table).rename_axis("index") for name, table in self.tbl.items()}
        self.as_dataframe = True

    def to_native(self) -> None:
        """Convert an externally supplied DataFrame result to native lists."""
        if not self.as_dataframe:
            return
        if self.err is not None:
            self.err = self.err.to_dict(orient="records")
        if self.bnd is not None:
            self.bnd = {name: table.to_dict(orient="split") for name, table in self.bnd.items()}
        if self.tbl is not None:
            self.tbl = {name: table.to_dict(orient="split") for name, table in self.tbl.items()}
        self.as_dataframe = False

    @staticmethod
    def parse_sizing(text: str) -> dict:
        """Extract the EP design loads (including user sizing factors) and component sizes."""
        result = {"zones": {}, "components": {}, "zone_details": {}, "pressure": None}
        for row in csv.reader(StringIO(text)):
            row = [value.strip() for value in row]
            if len(row) < 5:
                continue
            if row[0] == "Site:Location" and len(row) > 6:
                try:
                    result["pressure"] = float(row[6])
                except ValueError:
                    pass
                continue
            try:
                value = float(row[4])
            except ValueError:
                continue
            if row[0] == "Zone Sizing Information":
                key = (row[1].casefold(), row[2].casefold())
                result["zones"][key] = value
                if len(row) > 10:
                    try:
                        result["zone_details"][key] = (value, float(row[6]), float(row[9]), float(row[10]))
                    except ValueError:
                        pass
            elif row[0] == "Component Sizing Information":
                result["components"][(row[1].casefold(), row[2].casefold(), row[3].casefold())] = value
        return result
    
    @staticmethod
    def parse_audit(text:str) -> dict[str,int]:
        return {
            match.group("key"):int(match.group("value"))
            for match in re.finditer(r"(?P<key>\w+)=\s+(?P<value>\d+)", text)
        }
    
    @staticmethod
    def parse_err(text:str, *, as_dataframe:bool=True):
        time_match = re.search(r"Elapsed Time=(?P<hr>\d+)hr\s+(?P<min>\d+)min\s+(?P<sec>[\d\.]+)sec", text)
        time = (float(time_match.group("hr"))*3600 + float(time_match.group("min"))*60
                + float(time_match.group("sec"))) if time_match else None
        warnings = [match.groupdict() for match in re.finditer(
            r"\*\*\s*(?P<type>Warning|Severe|Fatal)\s*\*\*\s*(?P<title>[^\n]+)", text)]
        if as_dataframe:
            import pandas as pd
            warnings = pd.DataFrame(warnings, columns=["type","title"])
        return time, warnings

    @staticmethod
    def parse_bnd(text:str, *, as_dataframe:bool=True) -> dict:
        bnd = {}
        for match in re.finditer(r"(?P<key>\<[\w ]+\>)(?P<columns>(?:,\<[\w #:/\[\]]+\>)+)", text):
            name = re.sub("<|>", "", match.group("key"))
            columns = re.sub("(^,)|<|>", "", match.group("columns")).split(",")
            bnd[name] = {"columns": columns, "data": []}

        for match in re.finditer(r"\n\s*(?P<key>[\w ]+)(?P<body>(,[^,\n]+)+)", text):
            if match.group("key") not in bnd:
                continue
            table = bnd[match.group("key")]
            items = match.group("body").split(",")[1:]
            if len(items) > len(table["columns"]):
                raise ValueError("Invalid BND row width.")
            table["data"].append(items + [None] * (len(table["columns"]) - len(items)))
        if as_dataframe:
            import pandas as pd
            bnd = {name:pd.DataFrame(**table) for name,table in bnd.items()}
        return bnd

    @staticmethod
    def parse_table(text:str, extension:str, *, as_dataframe:bool=True) -> dict:
        if extension != "csv":
            raise ValueError("Only comma-formatted EnergyPlus tables are supported.")
        tbl = {}
        reports = re.finditer(r"\nREPORT:,(?P<reportname>[^,\r\n]+)\nFOR:,Meter\nCustom Monthly Report\n\n(?P<body>,.+?)\n{2,}", text, re.DOTALL)
        for report in reports:
            body = re.sub(r"(?<=\n)\s*,|^,", "", re.sub(r"\n\s*,+\s*\n", r"\n", report.group("body")))
            rows = list(csv.reader(StringIO(body)))
            tbl[report.group("reportname")] = EnergyPlusResult._table_from_rows(rows[0][1:], rows[1:])

        report = re.search(r"(?ms)^REPORT:,EPS_UNMET_ANNUAL\nFOR:,Entire Facility\nCustom Annual Report\n\n(?P<body>,,.+?)\n,+\n", text)
        if report is not None:
            rows = list(csv.reader(StringIO(report.group("body"))))
            fields = ["heating_hours", "heating_temperature", "heating_setpoint",
                      "cooling_hours", "cooling_temperature", "cooling_setpoint"]
            tbl["EPS_UNMET_ANNUAL"] = EnergyPlusResult._table_from_rows(fields, [row[1:8] for row in rows[1:]], empty="")
        if as_dataframe:
            import pandas as pd
            tbl = {name:pd.DataFrame(**table).rename_axis("index") for name,table in tbl.items()}
        return tbl

    @staticmethod
    def _table_from_rows(columns, rows, empty=None):
        """Native split form: explicit ordered columns, row labels and data."""
        if len(set(columns)) != len(columns) or any(len(row) != len(columns)+1 for row in rows):
            raise ValueError("Duplicate columns or inconsistent report row width.")
        index = [row[0] for row in rows]
        if len(set(index)) != len(index):
            raise ValueError("Duplicate report row labels.")
        data = [[value if value.strip() else empty for value in row[1:]] for row in rows]
        for i in range(len(columns)):
            values = [row[i] for row in data]
            try:
                converted = [float(value) if value is not None else None for value in values]
            except (ValueError, TypeError):
                continue
            for row, value in zip(data, converted):
                row[i] = value
        return {"columns": list(columns), "index": index, "data": data}

    @staticmethod
    def _native_table(table):
        return table if isinstance(table, dict) else table.to_dict(orient="split")

    @staticmethod
    def _native_err(err):
        return err if isinstance(err, list) else err.to_dict(orient="records")

    MONTHS = (
        "January", "February", "March", "April", "May", "June",
        "July", "August", "September", "October", "November", "December",
    )

    @classmethod
    def merge_segments(
        cls,
        segments:list[tuple[tuple[int,...], EnergyPlusResult]],
        *,
        elapsed:float,
        monthly_reports:set[str],
        as_dataframe:bool=True,
    ) -> EnergyPlusResult:
        """Combine disjoint weather-run segments without changing result schema.

        Monthly tables are additive energy/meter reports, split on whole months.
        Annual unmet temperature columns are weighted by their unmet hours.
        The first available structural result is representative, not additive.
        """
        result = cls(as_dataframe=False)
        result.time = elapsed
        result.err = [row for _, item in segments if item.err is not None for row in cls._native_err(item.err)]

        def add_message(kind, title):
            result.err.append({"type": kind, "title": title})

        metadata_invalid = False
        for attr in ("audit", "bnd", "sizing"):
            available = [getattr(item, attr) for _, item in segments if getattr(item, attr) is not None]
            if attr == "bnd":
                available = [{key: cls._native_table(value) for key, value in bnd.items()} for bnd in available]
            if available:
                setattr(result, attr, deepcopy(available[0]))
                if len(available) != len(segments) or any(
                    not cls._same_metadata(available[0], value) for value in available[1:]
                ):
                    # Audit contains run-dependent counters. For bnd and eio,
                    # distinct topology/sizing means the segments are not the
                    # same model, and therefore must not be combined silently.
                    metadata_invalid |= attr != "audit"
                    add_message(
                        "Warning" if attr == "audit" else "Severe",
                        f"RunPeriod segments have different {attr} information; first segment retained.",
                    )

        try:
            months = [month for group, _ in segments for month in group]
            if sorted(months) != list(range(1, 13)):
                raise ValueError("RunPeriod segments do not cover each calendar month exactly once.")
            if any(item.tbl is None for _, item in segments):
                raise ValueError("One or more RunPeriod segments have no tabular result.")
            if metadata_invalid:
                raise ValueError("RunPeriod segments have different topology or sizing.")
            if any(row["type"] == "Fatal" for row in result.err):
                raise ValueError("One or more RunPeriod segments reported Fatal errors.")

            tables = [{name: cls._native_table(table) for name, table in item.tbl.items()} for _, item in segments]
            names = list(tables[0])
            if any(set(table) != set(names) for table in tables[1:]):
                raise ValueError("RunPeriod segment report names differ.")

            merged = {}
            for name in names:
                if name == "EPS_UNMET_ANNUAL":
                    merged[name] = cls._merge_unmet_annual([table[name] for table in tables])
                elif (
                    name.upper() in monthly_reports
                    or re.fullmatch(r"EndUseEnergyConsumption.+Monthly", name, re.IGNORECASE)
                ):
                    merged[name] = cls._merge_monthly([
                        (months, item.tbl[name]) for months, item in segments
                    ])
                else:
                    raise ValueError(f"Unsupported RunPeriod report aggregation: {name!r}.")
            result.tbl = merged

        except (ValueError, TypeError, KeyError, IndexError) as error:
            # Do not expose a partial year's results as a successful annual run.
            result.tbl = None
            add_message("Severe", f"RunPeriod merge failed: {error}")
        if as_dataframe:
            result.to_dataframe()
        return result

    @staticmethod
    def _same_metadata(left, right) -> bool:
        if hasattr(left, "equals"):
            return hasattr(right, "equals") and left.equals(right)
        if isinstance(left, dict):
            return isinstance(right, dict) and left.keys() == right.keys() and all(
                EnergyPlusResult._same_metadata(left[key], right[key]) for key in left
            )
        if isinstance(left, (tuple, list)):
            return isinstance(right, (tuple, list)) and len(left) == len(right) and all(
                EnergyPlusResult._same_metadata(a, b) for a, b in zip(left, right)
            )
        if isinstance(left, (int, float)) and isinstance(right, (int, float)):
            return math.isclose(left, right, rel_tol=1e-6, abs_tol=1e-8)
        return left == right

    @classmethod
    def _merge_monthly(cls, segments:list[tuple[tuple[int,...], dict]]) -> dict:
        columns = segments[0][1]["columns"]
        footer = ["Annual Sum or Average", "Minimum of Months", "Maximum of Months"]
        rows = {}
        for months, table in segments:
            if (len(set(table["index"])) != len(table["index"])
                    or len(set(table["columns"])) != len(table["columns"])
                    or set(table["columns"]) != set(columns)):
                raise ValueError("Different or duplicate monthly report rows/columns.")
            if set(table["index"]) != set(cls.MONTHS) | set(footer):
                raise ValueError("Incomplete monthly report (months or footer missing).")
            expected = [cls.MONTHS[month-1] for month in months]
            order = [table["columns"].index(column) for column in columns]
            for month, row in zip(table["index"], table["data"]):
                if month in footer:
                    continue
                if month not in expected:
                    if any(value is not None and str(value).strip() not in ("", "-") for value in row):
                        raise ValueError("Monthly report contains data outside its RunPeriod.")
                    continue
                if month in rows:
                    raise ValueError("Overlapping calendar months in a monthly report.")
                values = [float(row[i]) for i in order]
                if any(not math.isfinite(value) for value in values):
                    raise ValueError("Non-finite core-period monthly values.")
                rows[month] = values
        data = [rows[month] for month in cls.MONTHS]
        additive_units = {"kwh", "wh", "j", "kj", "mj", "gj", "kg", "g", "m3", "m^3", "l"}
        for column, values in zip(columns, zip(*data)):
            match = re.search(r"\[([^\]]*)\]\s*$", column)
            unit = match.group(1).strip().casefold() if match else ""
            if unit not in additive_units and (unit or any(values)):
                raise ValueError(f"Non-additive or unknown monthly meter unit: {column!r}.")
        data += [[fn(values) for values in zip(*data)] for fn in (sum, min, max)]
        return {"columns": columns, "index": list(cls.MONTHS) + footer, "data": data}

    @staticmethod
    def _merge_unmet_annual(tables:list[dict]) -> dict:
        first = tables[0]
        fields = ["heating_hours", "heating_temperature", "heating_setpoint",
                  "cooling_hours", "cooling_temperature", "cooling_setpoint"]
        data = {zone: [0.0]*6 for zone in first["index"]}
        for table in tables:
            if (len(set(table["index"])) != len(table["index"])
                    or len(set(table["columns"])) != len(table["columns"])
                    or set(table["index"]) != set(first["index"])
                    or set(table["columns"]) != set(fields)):
                raise ValueError("Different zone rows or columns in EPS_UNMET_ANNUAL.")
            order = [table["columns"].index(field) for field in fields]
            for zone, row in zip(table["index"], table["data"]):
                result = data[zone]
                for i in (0, 3):
                    hours = float(row[order[i]])
                    if not math.isfinite(hours) or hours < 0:
                        raise ValueError("Invalid occupied unmet hours.")
                    result[i] += hours
                    if hours > 0:
                        for j in (i+1, i+2):
                            value = float(row[order[j]])
                            if not math.isfinite(value):
                                raise ValueError("Invalid occupied unmet temperatures.")
                            result[j] += hours * value
        for row in data.values():
            for i in (0, 3):
                if row[i] > 0:
                    row[i+1] /= row[i]
                    row[i+2] /= row[i]
        return {"columns": fields, "index": first["index"], "data": list(data.values())}

    def get_monthly_table(self, report_name:str, columns:dict[str,str]):
        """Read twelve monthly rows; retain the selected result representation."""
        if self.tbl is None:
            raise ValueError("Simulation has no parsed monthly tables.")
        tables = {str(name).strip().upper(): table for name, table in self.tbl.items()}
        key = report_name.strip().upper()
        if key not in tables:
            raise ValueError(f"Missing monthly report: {report_name}")
        table = self._native_table(tables[key])
        rows = {str(name).strip().upper(): row for name, row in zip(table["index"], table["data"])}
        names = {str(name).strip().upper(): i for i, name in enumerate(table["columns"])}
        if len(rows) != len(table["index"]) or len(names) != len(table["columns"]):
            raise ValueError(f"Duplicate rows or columns in {report_name}.")
        try:
            result = {name: [float(rows[month.upper()][names[column.strip().upper()]])
                             for month in self.MONTHS] for name, column in columns.items()}
        except (KeyError, TypeError, IndexError, ValueError) as error:
            raise ValueError(f"Incomplete or invalid monthly report {report_name}: {error}") from error
        if any(not math.isfinite(value) for values in result.values() for value in values):
            raise ValueError(f"Non-finite values in {report_name}.")
        if self.as_dataframe:
            import pandas as pd
            return pd.DataFrame(result, index=pd.Index(range(1, 13), name="month"))
        return result

    def get_demand_monthly(self, *, expected_system_count:int):
        """Return monthly sensible demand as building-total kWh."""
        if isinstance(expected_system_count, bool) or not isinstance(expected_system_count, int) or expected_system_count < 0:
            raise ValueError("expected_system_count must be a nonnegative integer.")
        if self.tbl is None:
            raise ValueError("Demand simulation has no parsed monthly tables.")
        if expected_system_count == 0:
            if any(str(name).strip().upper().startswith("EPS_DEMAND_MONTHLY") for name in self.tbl):
                raise ValueError("Demand reports exist for a model with no conditioned zones.")
            demand = {"heating": [0.0]*12, "cooling": [0.0]*12}
        else:
            demand = self.get_monthly_table("EPS_DEMAND_MONTHLY", {
                "heating": "EPS_DEMAND_HEATING [kWh]", "cooling": "EPS_DEMAND_COOLING [kWh]",
            })
        if self.as_dataframe:
            import pandas as pd
            if isinstance(demand, dict):
                demand = pd.DataFrame(demand, index=pd.Index(range(1, 13), name="month"))
            if (demand < 0).to_numpy().any():
                raise ValueError("Negative heating or cooling demand.")
            demand.attrs.update(unit="kWh", basis="building_total")
        elif any(value < 0 for values in demand.values() for value in values):
            raise ValueError("Negative heating or cooling demand.")
        return demand

# ---------------------------------------------------------------------------- #
#                                RUN ENERGYPLUS                                #
# ---------------------------------------------------------------------------- #

def find_executable_dir(version:Version|str):
    
    ep_dirname = Version.to_version_anyway(version).ep_dirname
    
    # package runtime directory
    if ep_dirname in os.listdir(Directory.ENERGYPLUS_DIR):
        return os.path.join(Directory.ENERGYPLUS_DIR, ep_dirname)
    
    # local PC (EnergyPlus default installation directory)
    elif ep_dirname in os.listdir("C:\\"):
        return os.path.join("C:\\", ep_dirname)
    
    # exception
    else:
        raise ExecutableEnergyPlusNotFoundError(
            f"EnergyPlus 버전 맞는걸로 안깔려있는듯"
        )
        
def run(
    idfpath:str|list[str],
    weather:str|list[str],
    *,
    ep_dir     =None,
    verbose    =True,
    output_dir =None,
    delete     =True,
    n:int      =1,
    as_dataframe:bool=True
    ) -> EnergyPlusResult|list[EnergyPlusResult]:
    
    _check_parallel_options(n, output_dir, delete)

    if isinstance(idfpath,str):
        idfpath = [idfpath]
    if isinstance(weather, str):
        weather = [weather]
    
    if len(idfpath) == 1 and len(weather) > 1:
        idfpath *= len(weather)
    elif len(idfpath) > 1 and len(weather) == 1:
        weather *= len(idfpath)
    elif len(idfpath) > 1 and len(weather) > 1 and len(idfpath) != len(weather):
        raise ValueError(
            f""
        )
    
    if len(idfpath) == 1:
        return run_single(idfpath[0], weather[0], verbose=verbose, ep_dir=ep_dir, output_dir=output_dir, delete=delete, n=n, as_dataframe=as_dataframe)
    
    else:
        multirun_iterator = tqdm(zip(idfpath, weather), ncols=100, desc="Running IDF files")
        return [
            run_single(idfpath_single, weather_single, verbose=False, ep_dir=ep_dir, delete=delete, n=n, as_dataframe=as_dataframe)
            for idfpath_single, weather_single in multirun_iterator
            ]

def run_single(
    idfpath:str,
    weather:str,
    *,
    verbose   =True,
    ep_dir    =None,
    output_dir=None,
    delete    =True,
    n:int     =1,
    as_dataframe:bool=True,
    ) -> EnergyPlusResult:
    
    _check_parallel_options(n, output_dir, delete)

    if n > 1:
        from .imugi import IDF
        idf = IDF.read_idf(idfpath, ensure_validity=False, encoding="UTF-8")
        return run_parallel_periods(idf, weather, ep_dir=ep_dir, n=n, verbose=verbose, as_dataframe=as_dataframe)

    with open(idfpath, encoding="UTF-8") as f:
        idf_text = f.read()
    
    if ep_dir is None:
        
        # parse string identifying the version
        ep_version_match = re.search(r"(\n|^)[^!]*?Version,[^;]*?(?P<version>\d{1,2}\.\d{1,2}\.?\d*)\.?\d*\s*;", idf_text)
        
        # If there is no such a text,
        if not ep_version_match:
            raise RuntimeError(
                f"Cannot determine the EnergyPlus version from the IDF text"
            )
        
        # find the EnergyPlus executable
        ep_dir = find_executable_dir(ep_version_match.group("version"))
    
    # launch
    if output_dir is None:
        output_dir = os.path.dirname(idfpath)
    
    run_dir = tempfile.mkdtemp(prefix=PackageInfo.NAME)
    status, output_files = _launch_energyplus(
        idfpath,
        weather,
        ep_dir ,
        run_dir,
        verbose=verbose,
    )
    
    valid_output_files = [file for file in output_files if file.endswith(EnergyPlusResult.SUPPORTED_EXTENSIONS)]
    copied_output_files = [os.path.join(output_dir, os.path.basename(file)) for file in valid_output_files]
    
    for file, copied_file in zip(valid_output_files, copied_output_files):
        shutil.copy(file, copied_file)
    shutil.rmtree(run_dir)
    
    epresult = EnergyPlusResult(*copied_output_files, as_dataframe=as_dataframe)
    
    if delete:
        for file in copied_output_files:
            os.remove(file)
        
    return epresult

def _check_parallel_options(n:int, output_dir, delete:bool) -> None:

    if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= 12:
        raise ValueError("n must be an integer between 1 and 12.")
    if n > 1 and (output_dir is not None or not delete):
        raise ValueError(
            "n > 1 returns one merged EnergyPlusResult only. "
            "Use n=1 to retain the original EnergyPlus output files."
        )

def _parallel_reports(idf) -> set[str]:

    # Relative external files cannot be rebound automatically in independent workers.
    if any(len(objects) for name, objects in idf.items()
           if name.casefold() == "schedule:file" or name.casefold().startswith("externalinterface")):
        raise ValueError("n > 1 does not support external schedule files or co-simulation interfaces.")

    for control in idf["SimulationControl"]:
        if control["Run Simulation for Weather File Run Periods"] == "No":
            raise ValueError("n > 1 requires a weather simulation.")
        if control["Run Simulation for Sizing Periods"] == "Yes":
            raise ValueError("n > 1 requires sizing-period result reporting to be disabled.")

    for style in idf["OutputControl:Table:Style"]:
        if str(style["Column Separator"]).casefold() != "comma":
            raise ValueError("n > 1 requires comma-formatted EnergyPlus tables.")

    # The result merger accepts monthly meter sums, not arbitrary averages
    # or extrema. Use the native IDF object fields rather than scanning text.
    custom_meters = {
        str(meter["Name"]).casefold()
        for kind in ("Meter:Custom", "Meter:CustomDecrement")
        for meter in idf[kind]
    }
    names = set()
    for report in idf["Output:Table:Monthly"]:
        fields = list(report.values())[2:]
        for meter, aggregation in zip(fields[::2], fields[1::2]):
            if meter is None and aggregation is None:
                continue
            if str(aggregation).casefold() != "sumoraverage":
                raise ValueError(f"Unsupported monthly aggregation: {report['Name']!r}.")
            if ":" not in str(meter) and str(meter).casefold() not in custom_meters:
                raise ValueError(f"n > 1 requires summed monthly meters: {meter!r}.")
        names.add(str(report["Name"]).upper())
    return names

def run_parallel_periods(
    idf,
    weather:str,
    *,
    ep_dir:str|None=None,
    n:int,
    verbose:bool=True,
    as_dataframe:bool=True,
    ) -> EnergyPlusResult:

    _check_parallel_options(n, None, True)
    started = perf_counter()
    if ep_dir is None:
        ep_dir = find_executable_dir(idf.version)
    monthly_reports = _parallel_reports(idf)
    groups = idf.split_runperiod(n)

    def run_period(group):
        months, text = group
        result = EnergyPlusResult(as_dataframe=False)
        result.err = []
        # Unique input and expansion path *and* unique EP output directory.
        # Never copy outputs over another worker's files.
        with tempfile.TemporaryDirectory(prefix=PackageInfo.NAME) as directory:
            source = os.path.join(directory, "period.idf")
            with open(source, "w", encoding="UTF-8") as file:
                file.write(text)
            run_dir = os.path.join(directory, "output")
            os.makedirs(run_dir)
            try:
                status, files = _launch_energyplus(
                    source, weather, ep_dir, run_dir, verbose=False,
                    progress=progress, progress_lock=progress_lock,
                )
                # Preserve diagnostics even if a fatal run lacks the elapsed-time
                # line required by the legacy parse_err function.
                diagnostics = []
                for file in files:
                    if file.endswith(".err"):
                        with open(file, encoding="UTF-8", errors="replace") as stream:
                            text = stream.read()
                        diagnostics.extend(match.groupdict() for match in re.finditer(
                            r"\*\*\s*(?P<type>Warning|Severe|Fatal)\s*\*\*\s*(?P<title>[^\n]+)",
                            text,
                        ))
                result.err = diagnostics
                parse_failed = False
                for file in files:
                    if file.endswith((".audit", ".bnd", ".eio", "tbl.csv")):
                        try:
                            parsed = EnergyPlusResult(file, as_dataframe=False)
                            for attr in ("audit", "bnd", "sizing", "tbl"):
                                value = getattr(parsed, attr)
                                if value is not None:
                                    setattr(result, attr, value)
                        except Exception as error:
                            parse_failed = True
                            result.err.append({"type": "Severe", "title": f"RunPeriod result parse failed: {error}"})
                ends = [file for file in files if file.endswith(".end")]
                success = False
                for file in ends:
                    with open(file, encoding="UTF-8", errors="replace") as stream:
                        success |= "EnergyPlus Completed Successfully" in stream.read()
                if status != 0 or not success or parse_failed:
                    result.err.append({"type": "Severe", "title": f"RunPeriod {months[0]}–{months[-1]} failed (return code {status})."})
                    result.tbl = None
            except Exception as error:
                # Do not discard other workers' diagnostics on one failure.
                if result.err is None:
                    result.err = []
                result.err.append({"type": "Severe", "title": f"RunPeriod {months[0]}–{months[-1]} failed: {error}"})
                result.tbl = None
        return months, result

    workers = min(n, os.cpu_count() or n)
    year = int(idf["RunPeriod"][0]["Begin Year"])
    total = (datetime(year, 12, 31) - datetime(year, 1, 1)).days + 1
    progress_lock = Lock()
    with (tqdm(total=total, ncols=100, desc="EP running...") if verbose else nullcontext()) as progress:
        with ThreadPoolExecutor(max_workers=workers) as executor:
            segments = list(executor.map(run_period, groups))

    result = EnergyPlusResult.merge_segments(
        segments, elapsed=perf_counter()-started, monthly_reports=monthly_reports, as_dataframe=as_dataframe,
    )
    result.time = perf_counter()-started
    if verbose and result.tbl is not None:
        print("EnergyPlus Completed Successfully.", file=sys.stderr, flush=True)
    return result

def _expand_idf(
    idfpath:str,
    ep_dir :str, 
    *,
    expanded_idfpath:str=None
    ) -> str:
    
    if expanded_idfpath is None:
        expanded_idfpath = re.sub(r"\.idf$",r"_expanded.idf", idfpath)
    
    temp_dir = tempfile.mkdtemp(prefix=PackageInfo.NAME)
    shutil.copy(idfpath, os.path.join(temp_dir, "in.idf"))
    shutil.copy(os.path.join(ep_dir, "ExpandObjects.exe"), os.path.join(temp_dir, "ExpandObjects.exe"))
    shutil.copy(os.path.join(ep_dir, "Energy+.idd"      ), os.path.join(temp_dir, "Energy+.idd"      ))
    
    expanding_result = subprocess.run(os.path.join(temp_dir, "ExpandObjects.exe"), capture_output=True, text=True, cwd=temp_dir)

    if (expanding_result.returncode == 0) and not re.match(".+No expanded file generated",expanding_result.stdout, re.DOTALL):
        shutil.copy(os.path.join(temp_dir, r"expanded.idf"), expanded_idfpath)
    else:
        shutil.copy(os.path.join(temp_dir, r"in.idf"), expanded_idfpath)
    shutil.rmtree(temp_dir)
    
    return expanded_idfpath

def _parse_runperiod_from_idf(idfpath) -> tuple[datetime]:
    
    with open(idfpath, encoding="UTF-8") as f:
        idf_text = f.read()
    
    runperiod_text = re.search(r"\n\s*RunPeriod\s*,[^;]+?(?=;)", idf_text).group(0)
    runperiod_text = re.sub(r"\s+","",re.sub(r"!.+?\n","", runperiod_text))
    runperiod_text = re.sub(r"(,\d+,\d+),(,\d+,\d+),,",rf"\1,{Setting.DEFAULT_YEAR}\2,{Setting.DEFAULT_YEAR},", runperiod_text)
    runperiod_int = [int(txt) for txt in runperiod_text.split(",")[2:8]]
    start_date = datetime(runperiod_int[2],runperiod_int[0],runperiod_int[1])
    end_date = datetime(runperiod_int[5],runperiod_int[3],runperiod_int[4])
    
    return start_date, end_date

def _verbose_idf_stdout(
    proc      :subprocess.Popen,
    start_date:datetime,
    end_date  :datetime,
    *,
    progress=None,
    progress_lock=None,
    ) -> None:

    total = (end_date - start_date).days + 1
    own_bar = progress is None
    if own_bar:
        progress = tqdm(total=total, ncols=100, desc="EP running...")

    lock = progress_lock or nullcontext()
    completed = 0
    simulating = False
    end_message = None
    for line in proc.stdout:
        if line.startswith(("EnergyPlus Completed Successfully", "EnergyPlus Terminated")):
            end_message = line.strip()
            continue
        if line.startswith("Starting Simulation"):
            simulating = True

        if not simulating and own_bar:
            print(f"\r{line.strip():<80}", end="", flush=True)

        if line.startswith("Continuing Simulation"):
            match = re.search(r"(?<=at )\d{2}/\d{2}(/\d{4})?(?= for)", line)
            if match is not None:
                date = match.group(0)
                if len(date) == 5:
                    date += f"/{start_date.year}"
                day = (datetime.strptime(date, r"%m/%d/%Y") - start_date).days
                day = min(total, max(completed, day))
                with lock:
                    progress.update(day - completed)
                completed = day

    if proc.wait() == 0:
        with lock:
            progress.update(total - completed)

    if own_bar:
        progress.close()
        if end_message is not None:
            print(end_message, file=sys.stderr, flush=True)
    return
    
def _launch_energyplus(
    idfpath:str,
    epwpath:str,
    ep_dir :str,
    run_dir:str,
    *,
    verbose:bool=True,
    progress=None,
    progress_lock=None,
    ) -> tuple[int, list[str]]:
    
    expanded_idfpath = _expand_idf(idfpath, ep_dir)
    
    output_signature = Path(expanded_idfpath).stem
    cmd = [
        os.path.join(ep_dir, r"EnergyPlus.exe"),
        "-d", run_dir         ,
        "-w", epwpath         ,
        "-p", output_signature,
        expanded_idfpath      ,
    ]
    
    if verbose or progress is not None:
        with subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            encoding="UTF-8", errors="replace", text=True, cwd=run_dir,
        ) as proc:
            start_date, end_date = _parse_runperiod_from_idf(idfpath)
            _verbose_idf_stdout(proc, start_date, end_date, progress=progress, progress_lock=progress_lock)
            status = proc.wait()
    
    else:
        run_result = subprocess.run(cmd, encoding="UTF-8", errors="replace", capture_output=True, text=True)
        status = run_result.returncode
              
    return status, [os.path.join(run_dir, filename) for filename in os.listdir(run_dir) if filename.startswith(output_signature)]
