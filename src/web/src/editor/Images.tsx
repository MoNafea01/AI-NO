import { msg } from "../i18n";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { useEffect, useId, useRef, useState } from "react";
import { type ApiNode, type ImageClass, type SmallImage } from "../api";
import { useApi } from "../where";
import { imagesText, unevenText } from "../images";
import { errorText } from "../ui";

/** On a Data Loader that reads a zip file: what is in it, before anything runs. */
export function ViewImages({ node }: { node: ApiNode }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="view-images">
      <button type="button" className="button" onClick={() => setOpen(true)}>
        {msg.images.viewImages}
      </button>
      {open && <ImagesDialog node={node} onClose={() => setOpen(false)} />}
    </div>
  );
}

function ImagesDialog({ node, onClose }: { node: ApiNode; onClose: () => void }) {
  const api = useApi();
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const [chosen, setChosen] = useState<ImageClass>();
  const file = String(node.params?.dataset_path ?? "");
  const { data, error } = useQuery({
    queryKey: ["images", node.id, file],
    queryFn: () => api.imageClasses(node.id),
    staleTime: 0,
    retry: false,
  });
  useEffect(() => ref.current?.showModal(), []);
  useEffect(() => {
    ref.current?.scrollTo(0, 0); // gives a promise in newer browsers, which React would take for a clean-up
  }, [chosen]);

  const most = Number(node.params?.images_per_class ?? 0);
  const largest = Math.max(1, ...(data?.classes ?? []).map((c) => c.count));
  return (
    <dialog ref={ref} className="dialog images-dialog" aria-labelledby={titleId} onClose={onClose}>
      <header>
        <h2 id={titleId} dir="auto">
          {chosen ? chosen.name : file.split(/[\\/]/).pop()}
        </h2>
        <button type="button" className="icon-button" aria-label={msg.images.close} title={msg.images.close} onClick={() => ref.current?.close()}>
          ×
        </button>
      </header>
      {error && (
        <p className="error" role="alert">
          {errorText(error)}
        </p>
      )}
      {!data && !error && (
        <p className="hint" role="status">
          {msg.images.openingTheImages}
        </p>
      )}
      {data && !chosen && (
        <>
          <p>
            {imagesText(data)}
            {most > 0 && data.classes.some((c) => c.count > most) && msg.images.thisNodeUsesAt(most.toLocaleString("en"))}
          </p>
          {!most && unevenText(data.classes) && <p className="hint">{unevenText(data.classes)}</p>}
          <ul className="by-answer image-classes">
            {data.classes.map((c) => (
              <li key={c.name}>
                <button type="button" onClick={() => setChosen(c)}>
                  <strong dir="auto">{c.name}</strong>
                  <div className="parts" aria-hidden="true">
                    <i style={{ width: `${(c.count / largest) * 100}%` }} />
                  </div>
                  <span>{c.count.toLocaleString("en")}</span>
                  {c.images.length > 0 && (
                    <div className="strip">
                      {c.images.map((i) => (
                        <Picture key={i.name} image={i} />
                      ))}
                    </div>
                  )}
                </button>
              </li>
            ))}
          </ul>
        </>
      )}
      {chosen && <OneClass node={node} file={file} of={chosen} onBack={() => setChosen(undefined)} />}
    </dialog>
  );
}

function OneClass({ node, file, of, onBack }: { node: ApiNode; file: string; of: ImageClass; onBack: () => void }) {
  const api = useApi();
  const pages = useInfiniteQuery({
    queryKey: ["images", node.id, file, of.name],
    queryFn: ({ pageParam }) => api.imagesOf(node.id, of.name, pageParam),
    initialPageParam: 0,
    getNextPageParam: (last, all) => {
      const shown = all.reduce((sum, p) => sum + p.images.length, 0);
      return last.images.length && shown < last.count ? shown : undefined;
    },
    retry: false,
  });
  const images = pages.data?.pages.flatMap((p) => p.images) ?? [];
  return (
    <>
      <div className="section-title">
        <button type="button" className="button quiet" autoFocus onClick={onBack}>
          {msg.images.allClasses}
        </button>
        {images.length > 0 && (
          <small>
            {msg.images.ofImages(images.length.toLocaleString("en"), of.count.toLocaleString("en"))}
          </small>
        )}
      </div>
      {pages.error && (
        <p className="error" role="alert">
          {errorText(pages.error)}
        </p>
      )}
      <ul className="example-list images">
        {images.map((i) => (
          <li key={i.name}>
            <Picture image={i} />
            <div>
              <small dir="auto" title={i.name}>
                {i.name.split("/").pop()}
              </small>
            </div>
          </li>
        ))}
      </ul>
      {pages.isFetching && (
        <p className="hint" role="status">
          {msg.images.openingTheImages}
        </p>
      )}
      {pages.hasNextPage && !pages.isFetching && (
        <button type="button" className="button" onClick={() => void pages.fetchNextPage()}>
          {msg.images.showMore}
        </button>
      )}
    </>
  );
}

const Picture = ({ image }: { image: SmallImage }) => (
  <span className="example-picture">
    {image.image ? <img src={`data:image/jpeg;base64,${image.image}`} alt="" /> : <em>{msg.images.cantBeRead}</em>}
  </span>
);
