;;;; SPDX-License-Identifier: LicenseRef-XGC-NonCommercial-1.0
;;;; Check only in-memory XML processing. No service or network is required.
(require :asdf)
(let ((base (uiop:ensure-directory-pathname
             (or (uiop:getenv "ROSLISP_XML_PATH") "/opt/ros/noetic/share/roslisp/"))))
  (asdf:initialize-source-registry
   `(:source-registry (:tree ,base) :ignore-inherited-configuration))
  (asdf:load-system :s-xml-rpc)
  (dolist (name '("s-xml" "s-xml-rpc"))
    (assert (equal (truename (merge-pathnames (format nil "~A/~A.asd" name name) base))
                   (truename (asdf:system-source-file name))))))
(assert (find-package :sb-bsd-sockets))
(assert (consp (s-xml:parse-xml-string "<root><child>42</child></root>")))
(let ((xml (s-xml-rpc:encode-xml-rpc-call "echo" "a&b" 42)))
  (assert (search "<methodName>echo</methodName>" xml))
  (assert (search "a&amp;b" xml))
  (assert (consp (s-xml:parse-xml-string xml))))
(format t "PASS ~A ~A, S-XML parsing and S-XML-RPC encoding~%"
        (lisp-implementation-type) (lisp-implementation-version))
