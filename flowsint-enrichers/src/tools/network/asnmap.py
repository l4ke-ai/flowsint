import json
import shlex
from typing import Any, Dict, List, Literal

from ..dockertool import DockerTool


class AsnmapTool(DockerTool):
    image = "projectdiscovery/asnmap"
    default_tag = "latest"

    def __init__(self):
        super().__init__(self.image, self.default_tag)

    @classmethod
    def name(cls) -> str:
        return "asnmap"

    @classmethod
    def description(cls) -> str:
        return "ASN mapping and network reconnaissance tool."

    @classmethod
    def category(cls) -> str:
        return "ASN discovery"

    def install(self) -> None:
        super().install()

    def version(self) -> str:
        try:
            output = self.client.containers.run(
                image=self.image,
                command="--version",
                remove=True,
                stderr=True,
                stdout=True,
            )
            output_str = output.decode()
            import re

            match = re.search(r"(v[\d\.]+)", output_str)
            version = match.group(1) if match else "unknown"
            return version
        except Exception as e:
            return f"unknown (error: {str(e)})"

    def update(self) -> None:
        # Pull the latest image
        self.install()

    def is_installed(self) -> bool:
        return super().is_installed()

    def launch(
        self,
        item: str,
        type: Literal["domain", "org", "ip", "asn"] = "domain",
        api_key: str | None = None,
    ) -> Dict[str, Any]:
        """Everything found for the item as one record: all ranges together,
        the rest from the first AS."""
        records = self._run_asnmap(item, type, api_key)
        if len(records) <= 1:
            return records[0] if records else {}

        def first(field: str) -> Any:
            return next((r[field] for r in records if r.get(field)), None)

        return {
            "as_range": [net for r in records for net in r.get("as_range") or []],
            "as_name": first("as_name"),
            "as_country": first("as_country"),
            "as_number": first("as_number"),
        }

    def launch_by_asn(
        self,
        item: str,
        type: Literal["domain", "org", "ip"],
        api_key: str | None = None,
    ) -> List[Dict[str, Any]]:
        """One record for each AS found: an organization can own several."""
        by_number: Dict[str, Dict[str, Any]] = {}
        for record in self._run_asnmap(item, type, api_key):
            if record.get("as_number"):
                by_number.setdefault(record["as_number"], record)
        return list(by_number.values())

    def _run_asnmap(
        self, item: str, type: str, api_key: str | None
    ) -> List[Dict[str, Any]]:
        flags = {"domain": "-d", "org": "-org", "ip": "-i", "asn": "-a"}
        if type not in flags:
            raise ValueError(
                f"Invalid type: '{type}'. Valid types are: {list(flags.keys())}"
            )
        flag = flags[type]

        # Prepare environment variables
        env = {}
        if api_key:
            env["PDCP_API_KEY"] = api_key

        try:
            # Use the -target argument as asnmap expects
            # The Docker client splits the command, a name may contain spaces
            result = super().launch(
                f"{flag} {shlex.quote(item)} -silent -json", environment=env
            )
            # asnmap returns newline-delimited JSON (one JSON object per line)
            lines = [line for line in result.split("\n") if line.strip()]
            if len(lines) == 1:
                return [json.loads(lines[0])]

            records = []
            for line in lines:
                try:
                    records.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
            return records
        except json.JSONDecodeError as e:
            raise RuntimeError(f"Failed to parse JSON output from asnmap: {str(e)}")
        except Exception as e:
            # Try to get more info from the container logs
            raise RuntimeError(
                f"Error running asnmap: {str(e)}. Output: {getattr(e, 'output', 'No output')}"
            )
