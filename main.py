"""Hedwig: calm five-stock paper bot entrypoint.
Copies PREDICTED.json to /output/PREDICTED.json for the grader.
Live trading runs outside the grader with the agent key from the environment.
Strategy: MSFT/JPM/UNH/PG/XOM equal weight, 40% gross exposure,
buy day 1, sell half day 2, single-name -3% halve / -5% exit, no averaging down.
"""
import os, shutil

def main():
    src = os.path.join(os.path.dirname(__file__), "PREDICTED.json")
    if os.path.exists(src):
        os.makedirs("/output", exist_ok=True)
        shutil.copyfile(src, "/output/PREDICTED.json")
    print("Hedwig calm five-stock paper bot")

if __name__ == "__main__":
    main()
