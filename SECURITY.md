# Security Policy

Store device, operation, and platform tokens in the protected configuration files described in the [ROSOrin integration guide](docs/ROSOrin只读接入.md). Keep credentials, private keys, and machine-specific environment files out of Git. Revoke and replace exposed credentials.

Use the robot's existing device account and ROS environment. Restrict the observer's local interfaces and use the deployment's TLS trust and authentication settings for platform communication.

Report reproducible issues through the repository's issue tracker. Include the ROS version, the affected adapter or platform operation, and logs with credentials removed.
