async (request) => {
  const engine = TextureRepaint.default || TextureRepaint;
  async function readBlob(url) {
    const response = await fetch(url);
    if (!response.ok) throw new Error('无法读取重绘输入文件');
    return response.blob();
  }
  function dataUrl(blob) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(reader.result);
      reader.onerror = () => reject(reader.error);
      reader.readAsDataURL(blob);
    });
  }
  const files = {};
  function save(name, url) {
    files[name] = url.slice(url.indexOf(',') + 1);
  }

  engine.setSettings({ resolution: request.resolution, viewResolution: request.view_resolution });
  const model = await engine.loadFile(new File([await readBlob(request.model_url)], request.model_name));
  if (request.part_id !== null) await engine.selectPart(request.part_id);
  if (engine.baseVisible() !== request.preserve_base) engine.toggleBase();
  const captures = request.batch ? await engine.captureBatch(request.batch) : [];
  for (const pose of request.poses) captures.push(await engine.capture(pose));
  if (!request.layers.length) {
    const views = captures.map((capture, index) => {
      const file = 'view-' + index + '.png';
      save(file, capture.image);
      return { index, name: capture.name, file };
    });
    return { model, views, files };
  }

  for (const [index, layer] of request.layers.entries()) {
    const { viewId } = captures[layer.view];
    const image = await dataUrl(await readBlob(layer.image));
    const mask = layer.mask ? await dataUrl(await readBlob(layer.mask)) : null;
    const viewMask = layer.mask_space === 'view' ? mask : null;
    const aligned = await engine.alignToCapture(viewId, image, layer.invert_mask ? null : viewMask);
    const kind = mask ? 'inpaint' : 'view';
    const { id } = await engine.useImage(viewId, aligned, kind, true);
    engine.setLayer(id, { opacity: layer.opacity });
    if (mask) {
      const uvMask = viewMask ? await engine.projectSurfaceMask(viewId, viewMask) : mask;
      await engine.setMask(id, uvMask);
      if (layer.invert_mask) engine.invertMask(id);
      save('layer-' + index + '-uv-mask.png', uvMask);
    }
  }
  const result = await engine.bake();
  for (const map of engine.listMaps()) save(map + '.png', engine.getMap(map));
  if (request.export_glb) {
    const modelFile = await engine.exportGLB();
    save('repainted.glb', await dataUrl(modelFile.blob));
  }
  return { model, metrics: result.metrics, files };
}
