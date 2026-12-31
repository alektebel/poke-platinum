#!/usr/bin/env python3
"""Add a profile and a scene collection called "Platinum" to OBS, ready to stream the live page. Touches nothing else.

    python -m tools.obs_setup [obs config folder]          then: obs --profile Platinum --collection Platinum

It writes no address and no key: those go in OBS under Settings, Stream. There is no microphone, camera or computer sound in it.
"""
import json
import os
import sys
import uuid

PAGE = "http://127.0.0.1:7795/?stream"
BASIC = """[General]
Name=Platinum

[Output]
Mode=Advanced
Reconnect=true
RetryDelay=2
MaxRetries=25

[AdvOut]
Encoder=obs_nvenc_h264_tex
AudioEncoder=ffmpeg_aac
TrackIndex=1
Track1Bitrate=128
ApplyServiceSettings=true
RecType=Standard
RecFilePath={home}
RecFormat2=mkv
RecEncoder=none
RecTracks=1

[Video]
BaseCX=1920
BaseCY=1080
OutputCX=1920
OutputCY=1080
FPSType=0
FPSCommon=30

[Audio]
SampleRate=48000
ChannelSetup=Stereo
"""
ENCODER = {"rate_control": "CBR", "bitrate": 6000, "keyint_sec": 2, "preset": "p5", "tune": "hq", "multipass": "qres", "profile": "high", "bf": 2}


def source(name, kind, settings, **more):
    return {"name": name, "uuid": str(uuid.uuid4()), "id": kind, "versioned_id": kind, "settings": settings, "mixers": 0, "sync": 0, "flags": 0, "volume": 1.0, "balance": 0.5,
            "enabled": True, "muted": False, "hotkeys": {}, "monitoring_type": 0, "private_settings": {}, **more}


def scenes():
    page = source("Pokémon Platinum", "browser_source", {"url": PAGE, "width": 1920, "height": 1080, "fps_custom": True, "fps": 30, "css": "", "reroute_audio": False, "shutdown": False, "restart_when_active": False})
    item = {"name": page["name"], "source_uuid": page["uuid"], "visible": True, "locked": True, "rot": 0.0, "align": 5, "bounds_type": 0, "bounds_align": 0, "crop_left": 0, "crop_top": 0,
            "crop_right": 0, "crop_bottom": 0, "id": 1, "group_item_backup": False, "pos": {"x": 0.0, "y": 0.0}, "scale": {"x": 1.0, "y": 1.0}, "bounds": {"x": 0.0, "y": 0.0},
            "scale_filter": "disable", "blend_method": "default", "blend_type": "normal", "private_settings": {}}
    scene = source("Game", "scene", {"id_counter": 1, "custom_size": False, "items": [item]})
    return {"name": "Platinum", "current_scene": "Game", "current_program_scene": "Game", "scene_order": [{"name": "Game"}], "sources": [page, scene], "groups": [], "transitions": [],
            "quick_transitions": [], "saved_projectors": [], "current_transition": "Fade", "transition_duration": 300, "preview_locked": False, "scaling_enabled": False, "modules": {}}


def main():
    root = os.path.join(sys.argv[1] if len(sys.argv) > 1 else os.path.expanduser("~/.config/obs-studio"), "basic")
    profile, collection = os.path.join(root, "profiles", "Platinum"), os.path.join(root, "scenes", "Platinum.json")
    if os.path.exists(profile) or os.path.exists(collection):
        raise SystemExit("OBS already has a Platinum profile or scene collection: nothing was changed")
    os.makedirs(profile)
    os.makedirs(os.path.dirname(collection), exist_ok=True)
    for name, text in (("basic.ini", BASIC.format(home=os.path.expanduser("~"))), ("streamEncoder.json", json.dumps(ENCODER)),
                       ("service.json", json.dumps({"type": "rtmp_custom", "settings": {"server": "", "key": "", "use_auth": False, "bwtest": False}}))):
        with open(os.path.join(profile, name), "w") as f:
            f.write(text)
    with open(collection, "w") as f:
        json.dump(scenes(), f, ensure_ascii=False, indent=1)
    print("added: obs --profile Platinum --collection Platinum")


if __name__ == "__main__":
    main()
