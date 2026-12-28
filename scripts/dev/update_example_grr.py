from pathlib import Path
from multiprocessing import Pool, cpu_count

from epsimple import GreenRetrofitModel


grmdir = Path(__file__).parents[2] / "examples/grm"
grrdir = Path(__file__).parents[2] / "examples/grr"


def _worker(grmpath:Path) -> None:
    
    grrpath = grrdir / grmpath.with_suffix(".grr").name
    
    grm = GreenRetrofitModel.from_grjson(grmpath)
    grr = grm.run()
    grr.write(grrpath)
    
    print(f"Updated: {grrpath.name}", flush=True)


def main():
    
    grrdir.mkdir(parents=True, exist_ok=True)
    grmpaths = sorted(grmdir.glob("*.grm"))
    
    if not grmpaths:
        return
    
    with Pool(processes=min(cpu_count(), len(grmpaths))) as pool:
        pool.map(_worker, grmpaths)


if __name__ == "__main__":
    main()