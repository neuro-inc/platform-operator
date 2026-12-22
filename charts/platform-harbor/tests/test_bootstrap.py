import os
import unittest
from copy import deepcopy
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from unittest.mock import patch

spec = spec_from_file_location(
    "bootstrap", Path(__file__).parents[1] / "files/bootstrap.py"
)


def load_bootstrap(scan):
    bootstrap = module_from_spec(spec)
    with patch.dict(
        os.environ,
        HARBOR_URL="http://harbor.test",
        HARBOR_ADMIN_PASSWORD="",
        HARBOR_PROJECT="test",
        CREDENTIALS_SECRET="credentials",
        S3_SECRET="s3",
        SCAN=scan,
        clear=True,
    ):
        spec.loader.exec_module(bootstrap)
    return bootstrap


bootstrap = load_bootstrap('{"enabled":true}')


class RobotTest(unittest.TestCase):
    def test_permissions(self):
        self.assertEqual(
            bootstrap.normalized(bootstrap.PERMISSIONS),
            [
                (
                    "project",
                    "test",
                    [
                        ("artifact", "list"),
                        ("artifact", "read"),
                        ("artifact-addition", "read"),
                        ("repository", "delete"),
                        ("repository", "pull"),
                        ("repository", "push"),
                        ("scanner", "read"),
                    ],
                ),
                ("system", "/", [("catalog", "read")]),
            ],
        )

    @patch.object(bootstrap, "call", return_value=(200, None))
    @patch.object(bootstrap, "harbor", return_value=(200, None))
    @patch.object(bootstrap, "find_robot")
    def test_update_once(self, find_robot, harbor, call):
        permissions = deepcopy(bootstrap.PERMISSIONS)
        project = permissions[1]
        project["access"] = [
            a for a in project["access"] if a["resource"] == "repository"
        ]
        robot = {"id": 7, "permissions": permissions, **bootstrap.DESIRED}
        find_robot.return_value = robot
        bootstrap.ensure_robot("api", "robot$api", "")
        harbor.assert_called_once_with(
            "PUT", "/robots/7", {**robot, "permissions": bootstrap.PERMISSIONS}
        )

        current = deepcopy(harbor.call_args.args[2])
        current["permissions"][1]["access"].reverse()
        current["permissions"].reverse()
        find_robot.return_value = current
        bootstrap.ensure_robot("api", "robot$api", "")
        harbor.assert_called_once()
        self.assertEqual(call.call_count, 2)

    @patch.object(bootstrap, "call", side_effect=[(401, None), (200, None)])
    @patch.object(bootstrap, "harbor", side_effect=[(201, {"id": 7}), (200, None)])
    @patch.object(bootstrap, "find_robot", return_value=None)
    def test_create_robot(self, find_robot, harbor, call):
        bootstrap.ensure_robot("api", "robot$api", "")
        create, reset = harbor.call_args_list
        self.assertEqual(create.args[:2], ("POST", "/robots"))
        self.assertEqual(create.args[2]["permissions"], bootstrap.PERMISSIONS)
        self.assertEqual(reset.args, ("PATCH", "/robots/7", {"secret": ""}))
        self.assertEqual(call.call_count, 2)

    def test_scanning_disabled(self):
        for scan in ("", '{"enabled":false}'):
            with self.subTest(scan=scan):
                disabled = load_bootstrap(scan)
                self.assertEqual(
                    disabled.normalized(disabled.PERMISSIONS),
                    [
                        ("project", "test", [("repository", a) for a in ("delete", "pull", "push")]),
                        ("system", "/", [("catalog", "read")]),
                    ],
                )

    @patch.object(bootstrap, "call", side_effect=[(401, None), (200, None)])
    @patch.object(bootstrap, "harbor", return_value=(200, None))
    @patch.object(bootstrap, "find_robot")
    def test_repair_existing_secret(self, find_robot, harbor, call):
        find_robot.return_value = {"id": 7, "permissions": bootstrap.PERMISSIONS, **bootstrap.DESIRED}
        bootstrap.ensure_robot("api", "robot$api", "")
        harbor.assert_called_once_with("PATCH", "/robots/7", {"secret": ""})
        self.assertEqual(call.call_count, 2)

    @patch.object(bootstrap, "call", return_value=(503, None))
    @patch.object(bootstrap, "harbor")
    @patch.object(bootstrap, "find_robot")
    def test_no_reset_on_service_error(self, find_robot, harbor, call):
        find_robot.return_value = {"id": 7, "permissions": bootstrap.PERMISSIONS, **bootstrap.DESIRED}
        with self.assertRaises(SystemExit):
            bootstrap.ensure_robot("api", "robot$api", "")
        harbor.assert_not_called()
