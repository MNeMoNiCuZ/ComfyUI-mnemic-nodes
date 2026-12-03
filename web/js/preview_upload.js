import { app } from "../../../scripts/app.js";
import { api } from "../../../scripts/api.js";

const MIME_EXTENSIONS = {
    "image/jpeg": "jpg",
    "image/vnd.radiance": "hdr",
    "image/vnd.microsoft.icon": "ico",
    "image/x-icon": "ico",
    "image/x-ms-bmp": "bmp",
    "audio/mpeg": "mp3",
    "audio/mp4": "m4a",
    "video/quicktime": "mov",
    "video/x-matroska": "mkv",
    "video/x-msvideo": "avi",
};

function previewFilename(file) {
    const type = file.type.split(";", 1)[0].trim();
    const subtype = /^(?:image|audio|video)\/(?:x-)?([a-z0-9]{1,10})$/.exec(type)?.[1];
    const extension = Object.hasOwn(MIME_EXTENSIONS, type) ? MIME_EXTENSIONS[type] : subtype;
    if (!extension) return null;
    const id = file.name.match(/[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i)?.[0];
    return `preview${id ? `-${id}` : ""}.${extension}`;
}

app.registerExtension({
    name: "mnemic.PreviewUpload",
    setup() {
        const fetchApi = api.fetchApi;
        api.fetchApi = function (route, options) {
            if (route === "/upload/image" && options?.body instanceof FormData) {
                const file = options.body.get("image");
                // ComfyUI's canvas can turn a dropped blob URL into a File with the URL as its name.
                const filename = file instanceof File && file.name.startsWith("blob:") && previewFilename(file);
                if (filename) {
                    const body = new FormData();
                    for (const [field, value] of options.body) {
                        if (field === "image" && value === file) body.append(field, file, filename);
                        else body.append(field, value);
                    }
                    return fetchApi.call(this, route, { ...options, body });
                }
            }
            return fetchApi.call(this, route, options);
        };
    },
});
