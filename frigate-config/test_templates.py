#!/usr/bin/env python3
"""Offline checks; requires PyYAML, jsonschema, Jinja2. Never contacts a camera."""
import argparse
import copy
import json
from pathlib import Path

import jsonschema
import yaml
from jinja2 import Environment, StrictUndefined

HERE = Path(__file__).resolve().parent


class UniqueLoader(yaml.SafeLoader):
    pass


def mapping(loader, node, deep=False):
    keys = [loader.construct_object(key, deep=deep) for key, _ in node.value]
    if len(keys) != len(set(keys)):
        raise ValueError("duplicate YAML keys")
    return yaml.SafeLoader.construct_mapping(loader, node, deep=deep)


UniqueLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, mapping)
UniqueLoader.add_constructor("!secret", lambda loader, node: loader.construct_scalar(node))


def load(name):
    return yaml.load((HERE / name).read_text(), Loader=UniqueLoader)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--schema", type=Path, required=True)
    args = parser.parse_args()
    config = load("config.yml")
    schema = json.loads(args.schema.read_text())
    jsonschema.validate(config, schema)
    experimental = copy.deepcopy(config)
    experimental["go2rtc"]["streams"].update(load("audio-experimental.yml")["go2rtc"]["streams"])
    jsonschema.validate(experimental, schema)
    camera = config["cameras"]["foscam_fi8910w"]
    assert "onvif" not in camera
    assert set(camera["ffmpeg"]["inputs"][0]["roles"]) == {"detect", "record"}
    assert camera["live"]["streams"]["Main"] in config["go2rtc"]["streams"]
    assert camera["live"]["height"] <= camera["detect"]["height"]
    stream = config["go2rtc"]["streams"]["foscam_fi8910w"][0]
    assert "/videostream.cgi?" in stream and "#video=h264" in stream
    # Same formatting mechanism used by Frigate's go2rtc config generator.
    substituted = stream.format(FRIGATE_FOSCAM_USER="test", FRIGATE_FOSCAM_PASSWORD="synthetic")
    assert "{" not in substituted
    assert "#audio=" not in stream

    ha = load("home-assistant-ptz.yaml")
    secrets = load("secrets.example.yaml")
    load("lovelace-card.yaml")
    compose = load("compose.example.yaml")["services"]["frigate"]
    assert compose["image"].endswith(":0.18.3")
    assert all(":5000" not in p and ":1984" not in p for p in compose["ports"])
    env = Environment(undefined=StrictUndefined)
    move = ha["script"]["foscam_frigate_move"]["sequence"]
    commands = move[0]["variables"]["commands"]
    allowed = env.from_string(move[1]["value_template"])
    command = env.from_string(move[2]["data"]["command"])
    expected = dict(commands)
    expected.update(preset_go=31, preset_set=30)
    for action, code in expected.items():
        values = dict(selected=action, preset_number=1, commands=commands)
        assert allowed.render(**values).strip() == "True"
        assert int(command.render(**values)) == code
    for preset in range(1, 17):
        for action, base in (("preset_go", 31), ("preset_set", 30)):
            values = dict(selected=action, preset_number=preset, commands=commands)
            assert allowed.render(**values).strip() == "True"
            assert int(command.render(**values)) == base + 2 * (preset - 1)
    for action, preset in (("unknown", 1), ("preset_go", 0), ("preset_set", 17)):
        assert allowed.render(selected=action, preset_number=preset, commands=commands).strip() == "False"
    stop = ha["script"]["foscam_frigate_stop"]["sequence"]
    assert stop[0]["target"]["entity_id"] == "script.foscam_frigate_move"
    assert stop[1]["repeat"]["for_each"] == [1, 3, 5, 7, 27, 29]
    url = secrets[ha["rest_command"]["foscam_frigate_decoder"]["url"]]
    assert "command=61&onestep=1" in env.from_string(url).render(command=61)
    print("PASS: unique YAML keys, Frigate schema (video and experimental audio), stream substitution,")
    print("      PTZ mappings, all 16 presets, invalid-input guards and complete stop sequence.")
    print("No camera or running Frigate/Home Assistant instance was contacted.")


if __name__ == "__main__":
    main()
