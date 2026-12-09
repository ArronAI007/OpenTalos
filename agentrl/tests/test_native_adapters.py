from pathlib import Path

from adapters.agent_lightning import AgentLightningAdapter, RLLMHarnessAdapter


def test_agentlightning_native_manifest_points_to_real_hook() -> None:
    adapter = AgentLightningAdapter(native_available=True)
    manifest = adapter.capture_manifest(
        capture_run_id="capture-1",
        control_plane_url="http://control.test",
        request={"upstream_base_url": "http://model.test/v1"},
    )
    assert adapter.capability.available is True
    assert "native_sdk" in adapter.capability.capabilities
    assert manifest["native"]["available"] is True
    hook = Path(manifest["native"]["hook_path"])
    assert hook.is_file()
    assert manifest["native"]["trainer_config"]["agentlightning.hooks"] == str(hook)


def test_rllm_native_manifest_points_to_flow_wrapper() -> None:
    adapter = RLLMHarnessAdapter(native_available=True)
    manifest = adapter.capture_manifest(
        capture_run_id="capture-1",
        control_plane_url="http://control.test",
        request={"agent_id": "opentalos"},
    )
    assert adapter.capability.available is True
    assert manifest["native"]["wrapper_class"] == "OpenTalosRLLMFlow"
    assert Path(manifest["native"]["bridge_path"]).is_file()
    assert manifest["episode_endpoint"].endswith(
        "/capture-runs/capture-1/episodes"
    )
