"""The public computer-use datasets looked at for training, each pinned to one revision."""

from dataclasses import dataclass

from public_data.remote import hub_url


@dataclass(frozen=True)
class Source:
    repo: str
    revision: str

    def url(self, path: str) -> str:
        return hub_url(self.repo, self.revision, path)


PROCUA = Source("nvidia/ProCUA-SFT", "120de7e954f851c2d24399230367f2b01ff815f9")
AGENTNET = Source("xlangai/AgentNet", "d76ee50a63fad81cfdbe576416757d7c2091ed50")
OSATLAS = Source("OS-Copilot/OS-Atlas-data", "e3a4c90c5f6129c25efdaa0671b08a11f7cb8f3f")
CUAGYM = Source("xlangai/CUA-Gym", "3c021d06e2b01bbb6ad28cfddec41d856e4a78c5")

ARCHIVES = {
    "ubuntu": [[AGENTNET.url(f"ubuntu_images/images.z{part:02d}") for part in range(1, 14)] + [AGENTNET.url("ubuntu_images/images.zip")]],
    "win_mac": [[AGENTNET.url(f"win_mac_images/images.z{part:02d}") for part in range(1, 24)] + [AGENTNET.url("win_mac_images/images.zip")]],
    "linux": [[OSATLAS.url("desktop_domain/linux_images.zip")]],
    "macos": [[OSATLAS.url("desktop_domain/macos_images.zip")]],
    "windows": [[OSATLAS.url(f"desktop_domain/windows_image_a{part}") for part in "abcd"]],
    "seeclick": [[OSATLAS.url(f"web_domain/seeclick_web_image_a{part}") for part in "abcd"]],
    "fineweb": [[OSATLAS.url(f"web_domain/fineweb_3m_s{part}.zip")] for part in (11, 12, 21, 22, 31, 32, 41, 42, 51, 52)],
}
