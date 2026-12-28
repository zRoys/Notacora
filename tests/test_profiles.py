from escriba.hardware import GPU, Hardware
from escriba.profiles import choose, step_down


def hw(ram=16.0, cores=6, avx2=True, gpus=(), laptop=False):
    return Hardware(os="Windows", os_version="10", arch="AMD64", cpu_name="Intel Core i5", physical_cores=cores,
                    logical_cores=cores * 2, avx2=avx2, avx512=False, ram_gb=ram, ram_available_gb=ram / 2,
                    disk_free_gb=100, gpus=list(gpus), is_laptop=laptop)


IRIS = GPU("Intel(R) Iris(R) Xe Graphics", "intel", integrated=True)


def test_office_laptops_without_gpu():
    assert choose(hw(ram=7.7, cores=10, gpus=[IRIS], laptop=True)).name == "cpu-ligero"   # i5-1235U, 8 GB
    assert choose(hw(ram=15.7, cores=6, gpus=[IRIS])).name == "cpu-equilibrado"        # i5-12400, 16 GB
    assert choose(hw(ram=3.8, cores=2)).name == "cpu-minimo"


def test_no_avx2_goes_minimum():
    assert choose(hw(ram=16, avx2=False)).name == "cpu-minimo"


def test_nvidia_tiers():
    assert choose(hw(gpus=[GPU("NVIDIA GeForce RTX 4070", "nvidia", 12.0, 8.9)])).name == "gpu"
    assert choose(hw(gpus=[GPU("NVIDIA GeForce GTX 1650", "nvidia", 4.0, 7.5)])).name == "gpu-basico"
    assert choose(hw(gpus=[GPU("NVIDIA GeForce GT 730", "nvidia", 2.0, 3.5)])).name == "cpu-equilibrado"
    assert choose(hw(gpus=[GPU("NVIDIA Quadro K620", "nvidia", 2.0, 5.0)])).whisper["device"] == "cpu"


def test_step_down_chain():
    h = hw(gpus=[GPU("RTX", "nvidia", 12.0, 8.9)])
    names, p = [], choose(h)
    while p:
        names.append(p.name)
        p = step_down(p, h)
    assert names == ["gpu", "gpu-basico", "cpu-equilibrado", "cpu-ligero", "cpu-minimo"]


def test_cpu_threads_and_forced():
    p = choose(hw(cores=6))
    assert p.whisper["device"] == "cpu" and p.whisper["cpu_threads"] == 6
    assert choose(hw(), "cpu-minimo").name == "cpu-minimo"


def test_whisper_model_by_cpu_power():
    assert choose(hw(ram=16, cores=6)).whisper["model"] == "large-v3-turbo"
    assert choose(hw(ram=16, cores=4, laptop=True)).whisper["model"] == "small"
    assert choose(hw(ram=8, cores=10)).whisper["model"] == "small"
    # i7-1355U: 10 núcleos, pero 8 son de bajo consumo
    assert choose(hw(ram=16, cores=10, laptop=True)).whisper["model"] == "small"


def test_cpu_only_ignores_gpu():
    p = choose(hw(ram=16, cores=6, gpus=[GPU("RTX", "nvidia", 12.0, 8.9)]), cpu_only=True)
    assert p.name == "cpu-equilibrado" and p.whisper["device"] == "cpu"
