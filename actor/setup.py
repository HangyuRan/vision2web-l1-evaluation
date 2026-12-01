"""Install the Vision2Web modules used by the Level-1 runners."""
from setuptools import find_packages, setup

setup(
    name="vision2web",
    version="1.0.0",
    description="Vision2Web benchmark modules for Level-1 evaluation",
    packages=find_packages(include=["vision2web", "vision2web.*"]),
    python_requires=">=3.11",
    install_requires=["openai>=1", "playwright>=1.40", "Pillow>=10"],
)
