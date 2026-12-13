"""The experiments, by the name the command line knows them by."""

from .chimes import ChimesExperiment
from .fm import FmExperiment

EXPERIMENTS = {"fm": FmExperiment, "chimes": ChimesExperiment}
